from uuid import uuid4

from ..contracts import Rejected, decode, encode
from ..coast_notices.index_storage import Connections
from .contracts import roster_manifest

RELAY_STORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS relay_roster (
  bay TEXT PRIMARY KEY, revision INTEGER NOT NULL, manifest TEXT NOT NULL, rows TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS relay_journal (
  order_id TEXT PRIMARY KEY, response TEXT NOT NULL, applied INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS relay_ack_log (
  operation_id TEXT PRIMARY KEY, request TEXT NOT NULL, response TEXT NOT NULL
) WITHOUT ROWID;
"""


class LocalRelayTransport:
    """Drives an in-process SyncRelay, used by the CLI and tests."""

    def __init__(self, relay):
        self.relay = relay

    def fetch(self, body):
        return self.relay.fetch(body)

    def acknowledge(self, body):
        return self.relay.acknowledge(body)

    def readback(self, body):
        return self.relay.readback(body)


class HttpRelayTransport:
    """Drives a remote relay service over HTTP with a station bearer token."""

    def __init__(self, origin, token, opener=None):
        from urllib.request import Request, urlopen
        from urllib.error import HTTPError
        self.origin = origin.rstrip('/')
        self.token = token
        self._request = Request
        self._urlopen = opener or urlopen
        self._http_error = HTTPError

    def _post(self, path, body):
        request = self._request(self.origin + path, data=encode(body).encode('utf-8'),
                                headers={'Content-Type': 'application/json',
                                         'Authorization': 'Bearer ' + self.token})
        try:
            with self._urlopen(request, timeout=10) as response:
                return decode(response.read().decode('utf-8'))
        except self._http_error as error:
            detail = decode(error.read().decode('utf-8'))
            raise Rejected(detail.get('error', 'relay-http-error'),
                           detail.get('message', 'relay request failed'), error.code) from error

    def fetch(self, body):
        from .contracts import FETCH_PATH
        return self._post(FETCH_PATH, body)

    def acknowledge(self, body):
        from .contracts import ACK_PATH
        return self._post(ACK_PATH, body)

    def readback(self, body):
        from .contracts import READBACK_PATH
        return self._post(READBACK_PATH, body)


class RelayStation:
    """A relay station holding its own durable copy of the bay rosters.

    Applying a correction replaces the bay's whole roster atomically, including
    an empty roster that records a withdrawal, so stale notices can never be
    left behind by a partial delta patch.
    """

    def __init__(self, path, station, transport):
        self.path = path
        self.station = station
        self.transport = transport
        self.connections = Connections(path)
        with self.connections.transaction(write=True) as db:
            db.executescript(RELAY_STORE_SCHEMA)

    def _next_order_id(self):
        return 'order-' + uuid4().hex[:16]

    def _apply_corrections(self, order):
        with self.connections.transaction(write=True) as db:
            for correction in order['corrections']:
                bay = correction['bay']
                rows = correction['rows']
                local_manifest = roster_manifest(bay, rows)
                if local_manifest != correction['manifest']:
                    raise Rejected('roster-manifest-mismatch',
                                   f'correction for {bay} failed its content check before it was applied', 502)
                db.execute('INSERT OR REPLACE INTO relay_roster VALUES (?,?,?,?)',
                           (bay, correction['revision'], correction['manifest'], encode(rows)))
            db.execute('INSERT OR REPLACE INTO relay_journal VALUES (?,?,?)',
                       (order['order_id'], encode(order), 1))

    def synchronize(self, bays=()):
        order_id = self._next_order_id()
        order = self.transport.fetch({'station': self.station, 'order_id': order_id,
                                      **({'bays': list(bays)} if bays else {})})
        # Re-fetching the same order after a broken connection must return the
        # identical correction order; the journal lets us reuse it safely.
        journal = self._stored_order(order_id)
        if journal is not None and journal != order:
            raise Rejected('order-changed', 'the server returned a different body for a known order_id', 502)
        self._apply_corrections(order)

        receipts = [{'bay': entry['bay'], 'revision': entry['revision'], 'manifest': entry['manifest']}
                    for entry in order['corrections']]
        operation_id = 'ack-' + order_id
        ack_body = {'station': self.station, 'order_id': order_id,
                    'operation_id': operation_id, 'receipts': receipts}
        acknowledged = self.transport.acknowledge(ack_body)
        self._record_ack(operation_id, ack_body, acknowledged)
        report = self.readback()
        return {'order': order, 'acknowledgement': acknowledged, 'readback': report}

    def _stored_order(self, order_id):
        with self.connections.transaction() as db:
            row = db.execute('SELECT response FROM relay_journal WHERE order_id=?', (order_id,)).fetchone()
            return decode(row[0]) if row else None

    def _record_ack(self, operation_id, request, response):
        with self.connections.transaction(write=True) as db:
            db.execute('INSERT OR REPLACE INTO relay_ack_log VALUES (?,?,?)',
                       (operation_id, encode(request), encode(response)))

    def roster(self, bay):
        with self.connections.transaction() as db:
            row = db.execute('SELECT revision,manifest,rows FROM relay_roster WHERE bay=?', (bay,)).fetchone()
        if row is None:
            raise Rejected('unknown-local-bay', f'the station holds no roster for {bay}', 404)
        return {'bay': bay, 'revision': row[0], 'manifest': row[1], 'rows': decode(row[2])}

    def local_rosters(self):
        with self.connections.transaction() as db:
            return [{'bay': bay, 'revision': revision, 'manifest': manifest, 'rows': decode(rows)}
                    for bay, revision, manifest, rows in db.execute(
                        'SELECT bay,revision,manifest,rows FROM relay_roster ORDER BY bay')]

    def readback(self):
        observed = [{'bay': entry['bay'], 'revision': entry['revision'], 'manifest': entry['manifest']}
                    for entry in self.local_rosters()]
        return self.transport.readback({'station': self.station, 'observed': observed})
