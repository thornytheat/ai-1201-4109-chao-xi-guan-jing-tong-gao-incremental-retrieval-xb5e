from dataclasses import dataclass
from hashlib import sha256

from ..contracts import Rejected, encode, identifier, integer, object_value

FETCH_PATH = '/api/relay/fetch'
ACK_PATH = '/api/relay/acknowledgements'
READBACK_PATH = '/api/relay/readback'


def station_name(value):
    return identifier(value, 'station')


def order_name(value):
    return identifier(value, 'order_id')


def bay_name(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 64:
        raise Rejected('invalid-bay', 'a bay must be a short nonblank string')
    return value.strip().casefold()


def row_payload(row):
    """Canonical station-facing copy of a catalog row (drops bookkeeping fields)."""
    return {key: value for key, value in row.items() if not key.startswith('_')}


def roster_for_edition(edition):
    """Partition the full current edition into complete per-bay rosters.

    Every bay that currently holds rows appears here. A bay whose last row was
    withdrawn is represented by an empty roster so a relay can delete it too.
    Rows missing an ``area`` are kept under an explicit ``unassigned`` bay
    instead of being silently dropped.
    """
    rosters = {}
    for row in edition.boardwalk_bulletin_records:
        area = row.get('area')
        bay = bay_name(area) if isinstance(area, str) and area.strip() else 'unassigned'
        rosters.setdefault(bay, []).append(row_payload(row))
    return {bay: tuple(sorted(rows, key=lambda item: item['id'])) for bay, rows in sorted(rosters.items())}


def roster_manifest(bay, rows):
    """Stable content hash over a bay's complete roster."""
    ordered = sorted((row_payload(row) for row in rows), key=lambda item: item['id'])
    digest = sha256(encode([bay, ordered]).encode('utf-8')).hexdigest()
    return digest[:24]


@dataclass(frozen=True)
class FetchRequest:
    station: str
    order_id: str
    bays: tuple[str, ...] = ()

    @classmethod
    def from_body(cls, body):
        data = object_value(body, 'fetch request')
        unknown = data.keys() - {'station', 'order_id', 'bays'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported fetch fields: ' + ', '.join(sorted(unknown)))
        bays = data.get('bays', [])
        if not isinstance(bays, list) or len(bays) > 100:
            raise Rejected('invalid-bays', 'bays must be a bounded list')
        return cls(station_name(data.get('station')), order_name(data.get('order_id')),
                   tuple(dict.fromkeys(bay_name(value) for value in bays)))


@dataclass(frozen=True)
class Acknowledgement:
    station: str
    order_id: str
    operation_id: str
    receipts: tuple[dict, ...]

    @classmethod
    def from_body(cls, body):
        data = object_value(body, 'acknowledgement')
        unknown = data.keys() - {'station', 'order_id', 'operation_id', 'receipts'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported acknowledgement fields: ' + ', '.join(sorted(unknown)))
        receipts = data.get('receipts', [])
        if not isinstance(receipts, list) or len(receipts) > 1000:
            raise Rejected('invalid-receipts', 'receipts must be a bounded list')
        normalised, seen = [], set()
        for receipt in receipts:
            entry = object_value(receipt, 'receipt')
            if set(entry) != {'bay', 'revision', 'manifest'}:
                raise Rejected('invalid-receipt', 'each receipt requires bay, revision and manifest')
            bay = bay_name(entry['bay'])
            if bay in seen:
                raise Rejected('duplicate-receipt-bay', 'a bay may be acknowledged once per order')
            seen.add(bay)
            if not isinstance(entry['manifest'], str) or not entry['manifest'].strip():
                raise Rejected('invalid-manifest', 'a receipt manifest must be a nonblank string')
            normalised.append({'bay': bay, 'revision': integer(entry['revision'], 'revision', 1),
                               'manifest': entry['manifest']})
        return cls(station_name(data.get('station')), order_name(data.get('order_id')),
                   identifier(data.get('operation_id'), 'operation_id'), tuple(normalised))


@dataclass(frozen=True)
class ReadbackRequest:
    station: str
    observed: tuple[dict, ...]

    @classmethod
    def from_body(cls, body):
        data = object_value(body, 'readback')
        unknown = data.keys() - {'station', 'observed'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported readback fields: ' + ', '.join(sorted(unknown)))
        observed = data.get('observed', [])
        if not isinstance(observed, list) or len(observed) > 1000:
            raise Rejected('invalid-readback', 'observed must be a bounded list')
        normalised, seen = [], set()
        for entry in observed:
            item = object_value(entry, 'observed bay')
            if set(item) != {'bay', 'revision', 'manifest'}:
                raise Rejected('invalid-receipt', 'each entry requires bay, revision and manifest')
            bay = bay_name(item['bay'])
            if bay in seen:
                raise Rejected('duplicate-readback-bay', 'a bay may be read back once')
            seen.add(bay)
            if not isinstance(item['manifest'], str) or not item['manifest'].strip():
                raise Rejected('invalid-manifest', 'a readback manifest must be a nonblank string')
            normalised.append({'bay': bay, 'revision': integer(item['revision'], 'revision', 1),
                               'manifest': item['manifest']})
        return cls(station_name(data.get('station')), tuple(normalised))
