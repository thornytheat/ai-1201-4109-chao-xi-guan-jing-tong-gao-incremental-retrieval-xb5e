from dataclasses import dataclass
from hashlib import sha256

from ..contracts import Rejected, encode, identifier, integer, object_value, words


@dataclass(frozen=True)
class BoardwalkBulletinAmendment:
    pier_version: int
    operation_id: str
    upserts: tuple[dict, ...]
    withdrawals: tuple[str, ...]
    revocations: tuple[str, ...]
    pier_rules: dict

    @classmethod
    def from_body(cls, pier_request_body):
        pier_request_body = object_value(pier_request_body, 'publication')
        unknown = pier_request_body.keys() - {'base', 'operation_id', 'upsert', 'remove', 'ban', 'settings'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported publication fields: ' + ', '.join(sorted(unknown)))
        boardwalk_bulletin_records = pier_request_body.get('upsert', [])
        if not isinstance(boardwalk_bulletin_records, list) or len(boardwalk_bulletin_records) > 3000:
            raise Rejected('invalid-rows', 'upsert must be a list of at most 3000 records')
        if any(not isinstance(boardwalk_bulletin, dict) for boardwalk_bulletin in boardwalk_bulletin_records):
            raise Rejected('invalid-rows', 'each row must be an object')
        pier_options = tuple(identifier(boardwalk_bulletin.get('id'), 'id') for boardwalk_bulletin in boardwalk_bulletin_records)
        withdrawn = tuple(identifier(key, 'remove') for key in words(pier_request_body.get('remove', []), 'remove'))
        banned = tuple(identifier(key, 'ban') for key in words(pier_request_body.get('ban', []), 'ban'))
        all_ids = (*pier_options, *withdrawn, *banned)
        if len(all_ids) != len(set(all_ids)):
            raise Rejected('overlapping-publication', 'an identifier may appear only once in an amendment')
        pier_rules = object_value(pier_request_body.get('settings', {}), 'settings')
        if not all_ids and not pier_rules:
            raise Rejected('empty-publication', 'an amendment requires at least one change')
        if any(key.startswith('_') for key in pier_rules):
            raise Rejected('invalid-settings', 'internal settings are reserved')
        for boardwalk_bulletin in boardwalk_bulletin_records:
            if any(key.startswith('_') for key in boardwalk_bulletin):
                raise Rejected('invalid-rows', 'internal row fields are reserved')
        return cls(integer(pier_request_body.get('base'), 'base'), identifier(pier_request_body.get('operation_id'), 'operation_id'),
                   tuple(boardwalk_bulletin_records), withdrawn, banned, pier_rules)


def pier_fingerprint(value):
    return sha256(encode(value).encode()).hexdigest()
