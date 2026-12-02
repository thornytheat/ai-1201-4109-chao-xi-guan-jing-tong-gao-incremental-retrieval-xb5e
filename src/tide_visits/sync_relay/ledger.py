from hashlib import sha256
from time import time

from ..contracts import Rejected, decode, encode
from ..coast_notices.index_storage import Connections, open_pier_release, tip
from .contracts import (ACK_PATH, FETCH_PATH, READBACK_PATH, Acknowledgement, FetchRequest, ReadbackRequest,
                        roster_for_edition, roster_manifest)

RELAY_SCHEMA = """
CREATE TABLE IF NOT EXISTS relay_cursors (
  station TEXT NOT NULL, bay TEXT NOT NULL, revision INTEGER NOT NULL,
  manifest TEXT NOT NULL, acknowledged_at INTEGER NOT NULL,
  PRIMARY KEY(station, bay)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS relay_orders (
  station TEXT NOT NULL, order_id TEXT NOT NULL,
  fingerprint TEXT NOT NULL, response TEXT NOT NULL,
  PRIMARY KEY(station, order_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS relay_acks (
  station TEXT NOT NULL, operation_id TEXT NOT NULL,
  fingerprint TEXT NOT NULL, response TEXT NOT NULL,
  PRIMARY KEY(station, operation_id)
) WITHOUT ROWID;
"""


def fingerprint(value):
    return sha256(encode(value).encode('utf-8')).hexdigest()


class SyncRelay:
    """Server side of the relay synchronisation protocol.

    The catalog remains the single source of truth. This ledger only remembers
    which bay rosters each relay station has already acknowledged, plus the
    correction orders and acknowledgements needed for safe retries.
    """

    def __init__(self, path):
        self.connections = Connections(path)
        with self.connections.transaction(write=True) as db:
            db.executescript(RELAY_SCHEMA)

    # ------------------------------------------------------------------ fetch
    def fetch(self, body):
        request = FetchRequest.from_body(body)
        digest = fingerprint(['fetch', body])
        with self.connections.transaction(write=True) as db:
            stored = db.execute('SELECT fingerprint,response FROM relay_orders WHERE station=? AND order_id=?',
                                (request.station, request.order_id)).fetchone()
            if stored is not None:
                if stored[0] != digest:
                    raise Rejected('order-id-in-use',
                                   'this order_id already describes a different correction order', 409)
                # A retried fetch after a broken connection replays the exact same order: it applies once.
                return decode(stored[1])

            head = tip(db)
            if not head:
                raise Rejected('catalog-empty', 'load a publication before synchronising a relay', 503)
            edition = open_pier_release(db, head)
            rosters = roster_for_edition(edition)
            cursors = {bay: (revision, manifest) for bay, revision, manifest in
                       db.execute('SELECT bay,revision,manifest FROM relay_cursors WHERE station=?',
                                  (request.station,))}
            known = set(rosters) | set(cursors)
            if request.bays:
                unknown = sorted(set(request.bays) - known)
                if unknown:
                    raise Rejected('unknown-bay', 'no such bay in this catalog: ' + ', '.join(unknown), 404)
                scope = [bay for bay in request.bays if bay in known]
            else:
                scope = sorted(known)

            corrections, recheck_scope = [], []
            for bay in scope:
                rows = rosters.get(bay, ())
                manifest = roster_manifest(bay, rows)
                acknowledged = cursors.get(bay)
                if acknowledged is None or acknowledged[0] != head or acknowledged[1] != manifest:
                    # The server decides the recheck scope and always sends the
                    # complete current roster, so withdrawn notices cannot survive
                    # a delta-only patch and unaffected bays are never re-counted.
                    corrections.append({'bay': bay, 'revision': head, 'manifest': manifest,
                                        'withdrawn': not rows, 'rows': [dict(row) for row in rows]})
                    recheck_scope.append(bay)

            response = {'station': request.station, 'order_id': request.order_id,
                        'release': head, 'live_release': head,
                        'recheck_scope': recheck_scope,
                        'corrections': corrections,
                        'corrected_at': int(time())}
            db.execute('INSERT INTO relay_orders VALUES (?,?,?,?)',
                       (request.station, request.order_id, digest, encode(response)))
            return response

    # ------------------------------------------------------------ acknowledge
    def acknowledge(self, body):
        acknowledgement = Acknowledgement.from_body(body)
        digest = fingerprint(['ack', body])
        with self.connections.transaction(write=True) as db:
            replay = db.execute('SELECT fingerprint,response FROM relay_acks WHERE station=? AND operation_id=?',
                                (acknowledgement.station, acknowledgement.operation_id)).fetchone()
            if replay is not None:
                if replay[0] != digest:
                    raise Rejected('operation-id-in-use',
                                   'this acknowledgement operation_id already describes different receipts', 409)
                return decode(replay[1])

            order_row = db.execute('SELECT response FROM relay_orders WHERE station=? AND order_id=?',
                                   (acknowledgement.station, acknowledgement.order_id)).fetchone()
            if order_row is None:
                raise Rejected('unknown-order', 'acknowledge an order previously returned by fetch', 404)
            order = decode(order_row[0])
            issued = {entry['bay']: entry for entry in order['corrections']}
            head = tip(db)
            now = int(time())
            applied_bays, rejected_bays = [], []
            for receipt in acknowledgement.receipts:
                bay = receipt['bay']
                if bay not in issued:
                    rejected_bays.append({'bay': bay, 'reason': 'not-in-order'})
                    continue
                correction = issued[bay]
                if receipt['revision'] != correction['revision'] or receipt['manifest'] != correction['manifest']:
                    # A late correction record cannot overwrite a newer roster already received by the station.
                    rejected_bays.append({'bay': bay, 'reason': 'stale-correction'})
                    continue
                current = db.execute('SELECT revision FROM relay_cursors WHERE station=? AND bay=?',
                                     (acknowledgement.station, bay)).fetchone()
                if current is not None and current[0] > correction['revision']:
                    rejected_bays.append({'bay': bay, 'reason': 'newer-roster-acknowledged'})
                    continue
                db.execute('INSERT OR REPLACE INTO relay_cursors VALUES (?,?,?,?,?)',
                           (acknowledgement.station, bay, correction['revision'], correction['manifest'], now))
                applied_bays.append(bay)

            pending = sorted(set(issued) - set(applied_bays) - {entry['bay'] for entry in rejected_bays})
            response = {'station': acknowledgement.station, 'order_id': acknowledgement.order_id,
                        'operation_id': acknowledgement.operation_id,
                        'release': head, 'acknowledged': applied_bays,
                        'rejected': rejected_bays, 'pending_bays': pending,
                        'recheck_scope': pending}
            db.execute('INSERT INTO relay_acks VALUES (?,?,?,?)',
                       (acknowledgement.station, acknowledgement.operation_id, digest, encode(response)))
            return response

    # ---------------------------------------------------------------- readback
    def readback(self, body):
        request = ReadbackRequest.from_body(body)
        with self.connections.transaction() as db:
            head = tip(db)
            if not head:
                raise Rejected('catalog-empty', 'load a publication before reading back a relay', 503)
            edition = open_pier_release(db, head)
            rosters = roster_for_edition(edition)
            cursors = {bay: (revision, manifest) for bay, revision, manifest in
                       db.execute('SELECT bay,revision,manifest FROM relay_cursors WHERE station=?',
                                  (request.station,))}
            observed = {entry['bay']: entry for entry in request.observed}
            matched, drift, missing = [], [], []
            # Readback reconciles every bay this station could hold: catalog bays plus
            # bays it has previously acknowledged. A bay acknowledged earlier but absent
            # from this readback is reported as missing so the next fetch can re-issue it.
            for bay in sorted(set(rosters) | set(cursors)):
                rows = rosters.get(bay, ())
                expected_manifest = roster_manifest(bay, rows)
                seen = observed.get(bay)
                if seen is None:
                    missing.append(bay)
                    continue
                if seen['manifest'] == expected_manifest and seen['revision'] == head:
                    matched.append(bay)
                else:
                    drift.append({'bay': bay, 'expected_manifest': expected_manifest,
                                  'observed_manifest': seen['manifest'],
                                  'expected_revision': head, 'observed_revision': seen['revision']})
            unknown = sorted(set(observed) - set(rosters))
            for bay in unknown:
                drift.append({'bay': bay, 'expected_manifest': None,
                              'observed_manifest': observed[bay]['manifest'],
                              'expected_revision': head, 'observed_revision': observed[bay]['revision']})
            in_sync = not drift and not missing and not unknown
            response = {'station': request.station, 'release': head, 'state': 'roster-current' if in_sync else 'roster-drift',
                        'matched': matched, 'drift': drift, 'missing_bays': missing,
                        'acknowledged_cursors': [
                            {'bay': bay, 'revision': revision, 'manifest': manifest}
                            for bay, (revision, manifest) in sorted(cursors.items())],
                        'recheck_scope': sorted({*(entry['bay'] for entry in drift), *missing})}
            return response

    # ------------------------------------------------------------- inspection
    def station_cursors(self, station):
        with self.connections.transaction() as db:
            return [{'bay': bay, 'revision': revision, 'manifest': manifest, 'acknowledged_at': stamp}
                    for bay, revision, manifest, stamp in db.execute(
                        'SELECT bay,revision,manifest,acknowledged_at FROM relay_cursors WHERE station=? ORDER BY bay',
                        (station,))]
