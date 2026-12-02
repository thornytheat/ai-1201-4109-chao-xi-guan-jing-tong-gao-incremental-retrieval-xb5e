from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from typing import Any
import json
import math
import re
from uuid import uuid4


class Rejected(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


def object_value(value: Any, label: str) -> dict:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise Rejected('invalid-object', f'{label} must be an object')
    return value


def integer(value, label, pier_minimum=0, maximum=4_102_444_800):
    if type(value) is not int or not pier_minimum <= value <= maximum:
        raise Rejected('invalid-integer', f'{label} must be an integer in [{pier_minimum}, {maximum}]')
    return value


def finite(value, label, pier_minimum=0.0, maximum=1_000_000.0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Rejected('invalid-number', f'{label} must be numeric')
    if not pier_minimum <= value <= maximum or not math.isfinite(value):
        raise Rejected('invalid-number', f'{label} is outside its allowed range')
    return float(value)


def identifier(value, label):
    if not isinstance(value, str) or re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,79}', value) is None:
        raise Rejected('invalid-identifier', f'{label} must be a stable identifier')
    return value


def words(value, label):
    if not isinstance(value, list) or len(value) > 100 or any(not isinstance(x, str) or not x.strip() for x in value):
        raise Rejected('invalid-list', f'{label} must be a list of nonblank strings')
    return tuple(dict.fromkeys(value))


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def decode(text):
    def keys(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise Rejected('duplicate-field', f'duplicate JSON field {key}', 400)
            data[key] = value
        return data

    def invalid_number(_):
        raise Rejected('invalid-number', 'non-finite JSON numbers are disallowed', 400)

    def read_float(value):
        pier_number = float(value)
        if not math.isfinite(pier_number):
            invalid_number(value)
        return pier_number

    document = json.loads(text, object_pairs_hook=keys, parse_constant=invalid_number, parse_float=read_float)
    if chr(92) + 'u' in text:
        try:
            encode(document).encode('utf-8')
        except UnicodeEncodeError as exc:
            raise Rejected('invalid-unicode', 'unpaired JSON surrogates are disallowed', 400) from exc
    return document


@dataclass(frozen=True)
class BoardwalkBulletinReader:
    subject: str = 'public'
    roles: tuple[str, ...] = ('public',)
    administrator: bool = False

    @property
    def owner_key(self):
        return encode([self.subject, *sorted(set(self.roles))])


@dataclass(frozen=True)
class RelayStationCredential:
    """A relay station authenticating the synchronisation endpoints."""
    station: str

    @property
    def administrator(self):
        return False

    @property
    def owner_key(self):
        return encode(['relay-station', self.station])


@dataclass(frozen=True)
class ObservationBookingNeed:
    text: str
    pier_as_of: int
    actor: BoardwalkBulletinReader
    pier_token: str
    limit: int
    options: dict
    previous: str | None = None
    pier_edition_id: int | None = None
    prior_focus: str = ''

    @classmethod
    def from_body(cls, pier_request_body, actor):
        data = object_value(pier_request_body, 'request')
        unknown = data.keys() - {'query', 'at', 'request_id', 'limit', 'options', 'revision', 'previous'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported request fields: ' + ', '.join(sorted(unknown)))
        text = data.get('query', '')
        if not isinstance(text, str) or not text.strip() or len(text) > 400:
            raise Rejected('invalid-query', 'query must contain between 1 and 400 characters')
        pier_token = identifier(data.get('request_id', uuid4().hex), 'request_id')
        previous = identifier(data['previous'], 'previous') if 'previous' in data else None
        pier_edition_id = integer(data['revision'], 'revision', 1) if 'revision' in data else None
        return cls(text, integer(data.get('at'), 'at'), actor, pier_token,
                   integer(data.get('limit', 6), 'limit', 1, 30),
                   object_value(data.get('options', {}), 'options'), previous, pier_edition_id)


@dataclass(frozen=True)
class BoardwalkBulletinEdition:
    pier_edition_id: int
    pier_head_version: int
    pier_rules: dict
    boardwalk_bulletin_records: tuple[dict, ...]
    postings: dict[str, dict[str, int]]
    authority: dict[str, dict] = field(repr=False)
    live_settings: dict = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class BoardwalkBulletinMatch:
    boardwalk_bulletin: dict
    pier_score: float
    pier_channels: tuple[str, ...] = ()
    pier_signals: dict = field(default_factory=dict)

    @property
    def key(self):
        return self.boardwalk_bulletin['id']

    def enrich(self, **new_values):
        return replace(self, pier_signals=self.pier_signals | new_values)


def ratio(value, label):
    try:
        pier_number = Decimal(str(value))
    except InvalidOperation as exc:
        raise Rejected('invalid-decimal', f'{label} is not decimal') from exc
    if not pier_number.is_finite() or not 0 <= pier_number <= 1:
        raise Rejected('invalid-decimal', f'{label} must be between zero and one')
    return pier_number
