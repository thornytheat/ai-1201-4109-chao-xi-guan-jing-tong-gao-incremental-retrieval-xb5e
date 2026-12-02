from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from tests.fixtures_local import CatalogCase
from tide_visits.contracts import Rejected
from tide_visits.server import Credentials, make_server
from tide_visits.sync_relay import (ACK_PATH, FETCH_PATH, READBACK_PATH, HttpRelayTransport, LocalRelayTransport,
                                    RelayStation, roster_for_edition, roster_manifest)


class RelayCase(CatalogCase):
    def setUp(self):
        super().setUp()
        self.station_dir = TemporaryDirectory()
        self.addCleanup(self.station_dir.cleanup)
        self.station_db = Path(self.station_dir.name) / 'station.sqlite'

    def station(self, name='station-east'):
        return RelayStation(self.station_db, name, LocalRelayTransport(self.portal.relay))


class TestRelayStation(RelayCase):
    def test_full_synchronisation_makes_station_match_catalog(self):
        station = self.station()
        outcome = station.synchronize()
        self.assertEqual(outcome['readback']['state'], 'roster-current')
        rosters = roster_for_edition(self.pier_edition)
        local = {entry['bay']: entry for entry in station.local_rosters()}
        self.assertEqual(set(local), set(rosters))
        for bay, rows in rosters.items():
            self.assertEqual(local[bay]['manifest'], roster_manifest(bay, rows))
            self.assertEqual(local[bay]['revision'], 1)

    def test_withdrawal_is_propagated_by_full_roster_replacement(self):
        station = self.station()
        station.synchronize()
        removed = self.first['id']
        self.assertIn(removed, {row['id'] for row in station.roster('north')['rows']})
        self.amend_pier(base=1, remove=[removed])
        outcome = station.synchronize()
        self.assertEqual(outcome['readback']['state'], 'roster-current')
        # A delta-only patch would have left this notice in place; the full roster removes it.
        self.assertNotIn(removed, {row['id'] for row in station.roster('north')['rows']})

    def test_station_state_survives_restart_and_second_sync_is_a_noop_scope(self):
        station = self.station()
        station.synchronize()
        reopened = RelayStation(self.station_db, 'station-east', LocalRelayTransport(self.portal.relay))
        self.assertEqual(reopened.readback()['state'], 'roster-current')
        follow_up = reopened.synchronize()
        self.assertEqual(follow_up['order']['recheck_scope'], [])
        self.assertEqual(follow_up['order']['corrections'], [])

    def test_ack_is_sent_exactly_once_even_when_synchronize_is_replayed(self):
        station = self.station()
        station.synchronize()
        with self.portal.relay.connections.transaction() as db:
            ack_count_before = db.execute('SELECT COUNT(*) FROM relay_acks').fetchone()[0]
        # Re-running against the same catalog creates a new empty order; no duplicate ack rows accumulate.
        station.synchronize()
        with self.portal.relay.connections.transaction() as db:
            ack_count_after = db.execute('SELECT COUNT(*) FROM relay_acks').fetchone()[0]
        self.assertEqual(ack_count_after, ack_count_before + 1)

    def test_partial_ack_then_retry_converges_without_re_counting_other_bays(self):
        # The station first holds the complete revision 1 roster and acknowledges everything.
        station = self.station()
        station.synchronize()
        # A new edition changes every bay. The station applies the whole order, but its
        # acknowledgement reply only carries one bay back (a partial receipt over a flaky link).
        self.amend_pier(base=1, upsert=[self.first | {'bulletin_heading': self.first['bulletin_heading'] + ' 修订'}])
        order = self.portal.relay.fetch({'station': 'station-east', 'order_id': 'partial-1'})
        all_bays = order['recheck_scope']
        north = next(item for item in order['corrections'] if item['bay'] == 'north')
        # Persist the complete new roster locally as if the correction was applied end to end.
        station._apply_corrections(order)
        self.portal.relay.acknowledge({'station': 'station-east', 'order_id': 'partial-1',
                                       'operation_id': 'ack-north',
                                       'receipts': [{'bay': 'north', 'revision': north['revision'],
                                                     'manifest': north['manifest']}]})
        # On retry the server scopes correction to still-pending bays; north is not re-counted,
        # and the already-applied roster still reconciles once the remaining receipts land.
        retry = station.synchronize()
        self.assertNotIn('north', retry['order']['recheck_scope'])
        self.assertEqual(set(retry['order']['recheck_scope']), set(all_bays) - {'north'})
        self.assertEqual(retry['readback']['state'], 'roster-current')


class TestRelayOverHttp(RelayCase):
    def setUp(self):
        super().setUp()
        self.authority = Credentials('operator-key', (), (('station-secret', 'station-east'),))
        self.http = make_server(self.portal, credentials=self.authority)
        thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.origin = f'http://127.0.0.1:{self.http.server_port}'

    def test_relay_endpoints_require_a_station_token(self):
        import json
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        body = json.dumps({'station': 'station-east', 'order_id': 'http-1'}).encode()
        request = Request(self.origin + FETCH_PATH, data=body, headers={'Content-Type': 'application/json'})
        with self.assertRaises(HTTPError) as denied:
            urlopen(request, timeout=3)
        self.assertEqual(denied.exception.code, 403)
        self.assertEqual(json.loads(denied.exception.read().decode())['error'], 'station-required')

    def test_end_to_end_synchronisation_over_http(self):
        station = RelayStation(self.station_db, 'station-east',
                               HttpRelayTransport(self.origin, 'station-secret'))
        outcome = station.synchronize()
        self.assertEqual(outcome['readback']['state'], 'roster-current')
        self.assertTrue(station.local_rosters())

    def test_routes_advertise_relay_endpoints(self):
        import json
        from urllib.request import urlopen
        with urlopen(self.origin + '/routes', timeout=3) as response:
            posted = json.loads(response.read().decode())['routes']['POST']
        for path in (FETCH_PATH, ACK_PATH, READBACK_PATH):
            self.assertIn(path, posted)
