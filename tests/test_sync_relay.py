from tests.fixtures_local import CatalogCase
from tide_visits.contracts import Rejected
from tide_visits.sync_relay import roster_for_edition, roster_manifest


class TestRosterPartitioning(CatalogCase):
    def test_edition_partitions_rows_into_complete_bay_rosters(self):
        rosters = roster_for_edition(self.pier_edition)
        self.assertIn('north', rosters)
        north_ids = {row['id'] for row in rosters['north']}
        self.assertTrue(north_ids)
        for row in rosters['north']:
            self.assertEqual(row['area'], 'north')
            self.assertNotIn('_revision', row)

    def test_manifest_changes_when_a_row_is_withdrawn_or_updated(self):
        before = roster_manifest('north', roster_for_edition(self.pier_edition)['north'])
        self.amend_pier(remove=[self.first['id']])
        after = roster_for_edition(self.portal.pier_registry.pier_snapshot())['north']
        self.assertNotEqual(before, roster_manifest('north', after))
        self.assertNotIn(self.first['id'], {row['id'] for row in after})


class TestCorrectionOrders(CatalogCase):
    def fetch(self, station='station-east', order_id='order-1', **extra):
        return self.portal.relay.fetch({'station': station, 'order_id': order_id} | extra)

    def test_first_fetch_rechecks_every_bay_with_full_rosters(self):
        order = self.fetch()
        rosters = roster_for_edition(self.pier_edition)
        self.assertEqual(order['release'], 1)
        self.assertEqual(sorted(order['recheck_scope']), sorted(rosters))
        self.assertEqual(len(order['corrections']), len(rosters))
        for correction in order['corrections']:
            expected = rosters[correction['bay']]
            self.assertEqual(correction['manifest'], roster_manifest(correction['bay'], expected))
            self.assertEqual({row['id'] for row in correction['rows']}, {row['id'] for row in expected})

    def test_retried_fetch_returns_the_same_order_and_applies_once(self):
        first = self.fetch()
        replay = self.fetch()
        self.assertEqual(first, replay)
        # The stored order count must stay at one even when the connection broke mid-flight.
        with self.portal.relay.connections.transaction() as db:
            count = db.execute('SELECT COUNT(*) FROM relay_orders').fetchone()[0]
        self.assertEqual(count, 1)

    def test_same_order_id_with_different_scope_conflicts(self):
        self.fetch(order_id='order-x')
        with self.assertRaises(Rejected) as conflict:
            self.fetch(order_id='order-x', bays=['north'])
        self.assertEqual(conflict.exception.code, 'order-id-in-use')

    def test_fetch_before_any_publication_is_a_clean_503(self):
        from tide_visits.portal import BoardwalkBulletinDesk
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as workspace:
            empty = BoardwalkBulletinDesk(Path(workspace) / 'empty.sqlite')
            with self.assertRaises(Rejected) as missing:
                empty.relay.fetch({'station': 'fresh', 'order_id': 'o'})
            self.assertEqual(missing.exception.code, 'catalog-empty')

    def test_unknown_bay_is_rejected(self):
        with self.assertRaises(Rejected) as unknown:
            self.fetch(order_id='order-bad', bays=['marina-trench'])
        self.assertEqual(unknown.exception.code, 'unknown-bay')


class TestAcknowledgements(CatalogCase):
    def _order(self, station='station-east', order_id='order-1', **extra):
        return self.portal.relay.fetch({'station': station, 'order_id': order_id} | extra)

    def _ack(self, order, station='station-east', operation_id='ack-1', receipts=None):
        receipts = receipts if receipts is not None else [
            {'bay': item['bay'], 'revision': item['revision'], 'manifest': item['manifest']}
            for item in order['corrections']]
        return self.portal.relay.acknowledge({'station': station, 'order_id': order['order_id'],
                                              'operation_id': operation_id, 'receipts': receipts})

    def test_acknowledgement_records_cursors_and_is_idempotent(self):
        order = self._order()
        once = self._ack(order)
        self.assertEqual(once['acknowledged'], sorted(item['bay'] for item in order['corrections']))
        again = self._ack(order)
        self.assertEqual(once, again)
        with self.portal.relay.connections.transaction() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM relay_acks').fetchone()[0], 1)

    def test_duplicate_ack_operation_with_other_receipts_conflicts(self):
        order = self._order()
        self._ack(order, operation_id='shared-ack')
        with self.assertRaises(Rejected) as conflict:
            self._ack(order, operation_id='shared-ack', receipts=[])
        self.assertEqual(conflict.exception.code, 'operation-id-in-use')

    def test_acknowledging_an_unknown_order_is_rejected(self):
        with self.assertRaises(Rejected) as unknown:
            self.portal.relay.acknowledge({'station': 'station-east', 'order_id': 'ghost',
                                          'operation_id': 'ack-ghost', 'receipts': []})
        self.assertEqual(unknown.exception.code, 'unknown-order')

    def test_late_correction_cannot_overwrite_a_newer_roster(self):
        first = self._order(order_id='order-1')
        self._ack(first, operation_id='ack-1')
        # A new edition changes the north bay; acknowledge it first.
        self.amend_pier(base=1, remove=[self.first['id']])
        second = self._order(order_id='order-2')
        north_correction = next(item for item in second['corrections'] if item['bay'] == 'north')
        self._ack(second, operation_id='ack-2')
        # Replaying the stale revision 1 receipt for north must not move the cursor back.
        stale = [{'bay': 'north', 'revision': 1,
                  'manifest': next(item for item in first['corrections'] if item['bay'] == 'north')['manifest']}]
        late = self.portal.relay.acknowledge({'station': 'station-east', 'order_id': 'order-1',
                                              'operation_id': 'ack-late', 'receipts': stale})
        self.assertEqual(len(late['rejected']), 1)
        self.assertEqual(late['rejected'][0]['bay'], 'north')
        self.assertIn(late['rejected'][0]['reason'], {'stale-correction', 'newer-roster-acknowledged'})
        cursor = next(row for row in self.portal.relay.station_cursors('station-east') if row['bay'] == 'north')
        self.assertEqual(cursor['revision'], north_correction['revision'])
        self.assertEqual(cursor['manifest'], north_correction['manifest'])

    def test_partial_acknowledgement_leaves_remaining_bays_for_recheck(self):
        order = self._order(order_id='order-all')
        bays = sorted(item['bay'] for item in order['corrections'])
        first_bay = bays[0]
        partial = self._ack(order, operation_id='ack-partial',
                            receipts=[{'bay': first_bay,
                                       'revision': next(c['revision'] for c in order['corrections'] if c['bay'] == first_bay),
                                       'manifest': next(c['manifest'] for c in order['corrections'] if c['bay'] == first_bay)}])
        self.assertEqual(partial['acknowledged'], [first_bay])
        self.assertEqual(partial['pending_bays'], sorted(set(bays) - {first_bay}))
        # The server, not the station, decides the recheck scope: the next fetch repeats only pending bays.
        follow_up = self._order(order_id='order-follow')
        self.assertEqual(sorted(follow_up['recheck_scope']), sorted(set(bays) - {first_bay}))
        self.assertNotIn(first_bay, follow_up['recheck_scope'])

    def test_bay_filter_limits_recheck_without_disturbing_other_bays(self):
        order = self.portal.relay.fetch({'station': 'station-east', 'order_id': 'north-only', 'bays': ['north']})
        self.assertEqual(order['recheck_scope'], ['north'])


class TestReadback(CatalogCase):
    def _sync_station(self, station='station-east'):
        order = self.portal.relay.fetch({'station': station, 'order_id': 'order-1'})
        self.portal.relay.acknowledge({'station': station, 'order_id': 'order-1', 'operation_id': 'ack-1',
                                       'receipts': [{'bay': c['bay'], 'revision': c['revision'], 'manifest': c['manifest']}
                                                    for c in order['corrections']]})
        return order

    def _observed(self, order):
        return [{'bay': c['bay'], 'revision': c['revision'], 'manifest': c['manifest']}
                for c in order['corrections']]

    def test_readback_matches_after_a_full_sync(self):
        order = self._sync_station()
        report = self.portal.relay.readback({'station': 'station-east', 'observed': self._observed(order)})
        self.assertEqual(report['state'], 'roster-current')
        self.assertFalse(report['drift'])
        self.assertFalse(report['missing_bays'])

    def test_readback_detects_drift_after_a_new_edition(self):
        order = self._sync_station()
        self.amend_pier(base=1, remove=[self.first['id']])
        report = self.portal.relay.readback({'station': 'station-east', 'observed': self._observed(order)})
        self.assertEqual(report['state'], 'roster-drift')
        drifted_bays = {entry['bay'] for entry in report['drift']}
        self.assertIn('north', drifted_bays)
        self.assertIn('north', report['recheck_scope'])

    def test_readback_flags_missing_bays(self):
        order = self._sync_station()
        observed = self._observed(order)
        report = self.portal.relay.readback({'station': 'station-east', 'observed': observed[:1]})
        self.assertEqual(report['state'], 'roster-drift')
        self.assertTrue(report['missing_bays'])


class TestRelayDurabilityAndConcurrency(CatalogCase):
    def test_concurrent_fetch_with_one_order_id_persists_a_single_order(self):
        from concurrent.futures import ThreadPoolExecutor
        body = {'station': 'station-east', 'order_id': 'hot-order'}

        def fetch(_):
            try:
                return self.portal.relay.fetch(dict(body))
            except Rejected as error:
                return error.code

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(fetch, range(4)))
        orders = [result for result in results if isinstance(result, dict)]
        self.assertTrue(orders)
        self.assertTrue(all(order == orders[0] for order in orders))
        with self.portal.relay.connections.transaction() as db:
            count = db.execute('SELECT COUNT(*) FROM relay_orders WHERE station=? AND order_id=?',
                               ('station-east', 'hot-order')).fetchone()[0]
        self.assertEqual(count, 1)

    def test_cursors_and_orders_survive_a_server_restart(self):
        from pathlib import Path
        from tide_visits.portal import BoardwalkBulletinDesk
        order = self.portal.relay.fetch({'station': 'station-east', 'order_id': 'persist-1'})
        self.portal.relay.acknowledge({'station': 'station-east', 'order_id': 'persist-1',
                                       'operation_id': 'ack-persist',
                                       'receipts': [{'bay': c['bay'], 'revision': c['revision'],
                                                     'manifest': c['manifest']} for c in order['corrections']]})
        reopened = BoardwalkBulletinDesk(self.path)
        cursors = {row['bay']: row for row in reopened.relay.station_cursors('station-east')}
        self.assertEqual(set(cursors), {c['bay'] for c in order['corrections']})
        # Replaying the same order id after restart returns the stored correction order unchanged.
        self.assertEqual(reopened.relay.fetch({'station': 'station-east', 'order_id': 'persist-1'}), order)

    def test_two_stations_keep_independent_cursors(self):
        first = self.portal.relay.fetch({'station': 'station-east', 'order_id': 'east-1'})
        self.portal.relay.acknowledge({'station': 'station-east', 'order_id': 'east-1', 'operation_id': 'east-ack',
                                       'receipts': [{'bay': c['bay'], 'revision': c['revision'], 'manifest': c['manifest']}
                                                    for c in first['corrections']]})
        west = self.portal.relay.fetch({'station': 'station-west', 'order_id': 'west-1'})
        self.assertEqual(west['recheck_scope'], first['recheck_scope'])
        self.assertEqual(self.portal.relay.station_cursors('station-west'), [])
        self.assertTrue(self.portal.relay.station_cursors('station-east'))
