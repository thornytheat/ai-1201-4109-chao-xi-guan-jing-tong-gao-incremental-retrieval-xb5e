from dataclasses import dataclass, field

from ..contracts import ObservationBookingNeed, Rejected, finite, words

AREA = 'bay'


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class ObservationBookingNeedQuery:
    observation_booking_need: ObservationBookingNeed
    pier_terms: tuple[str, ...]
    pier_area: str
    pier_minimum: float
    required: frozenset[str]
    pier_changes: tuple[dict, ...] = ()
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_harbor_notices: str | None = None
    pier_constraints: dict[str, float] = field(default_factory=dict)


@dataclass
class ObservationBookingNeedDraft:
    text: str
    pier_area: str
    pier_minimum: float
    pier_terms: tuple[str, ...] = ()
    pier_changes: list[dict] = field(default_factory=list)
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_harbor_notices: str | None = None


def start(observation_booking_need, rules):
    pier_chosen = observation_booking_need.options.get(AREA, rules.get('bay_default', ''))
    if not isinstance(pier_chosen, str) or len(pier_chosen.strip()) > 64:
        raise Rejected('invalid-area', f'{AREA} must be a short string')
    pier_minimum = finite(observation_booking_need.options.get('minimum', 0), 'minimum', maximum=100_000)
    required = words(observation_booking_need.options.get('observation_booking_need_requires', []), 'observation_booking_need_requires')
    return ObservationBookingNeedDraft(observation_booking_need.text, pier_chosen.strip().casefold(), pier_minimum), frozenset(tag.casefold() for tag in required)


def review_areas(pier_rules):
    areas = pier_rules.get('bay_coverage', [])
    if not isinstance(areas, list) or len(areas) > 100:
        raise Rejected('invalid-areas', 'areas must be a bounded list')
    normal = [value.strip().casefold() for value in words(areas, 'bay_coverage')]
    if len(set(normal)) != len(normal) or any(len(value) > 64 for value in normal):
        raise Rejected('invalid-areas', 'area names must be distinct after normalization')
    if areas != normal:
        raise Rejected('invalid-areas', 'published areas must use their canonical lowercase names')
    default = pier_rules.get('bay_default', '')
    if normal and default not in normal:
        raise Rejected('invalid-default-area', 'default_area must belong to published coverage')
    return normal


def allow_required_terms(required, pier_rules):
    if 'observation_booking_need_allowed_facets' not in pier_rules:
        return
    allowed = {tag.casefold() for tag in words(pier_rules['observation_booking_need_allowed_facets'], 'observation_booking_need_allowed_facets')}
    if not required <= allowed:
        raise Rejected('invalid-required-tag', 'one or more constraints are outside this catalog')


OBSERVATION_BOOKING_NEED = {'boardwalk_clear_cm': (400.0, 'min'), 'group_entry_slots': (250.0, 'min'), 'tidal_headroom_cm': (400.0, 'min'), 'booking_gate_minutes': (120.0, 'max')}


def read_observation_booking_need(options):
    pier_payload = options.get('observation_booking_need', {})
    if not isinstance(pier_payload, dict):
        raise Rejected('invalid-pier-requirements', 'supply requirements as named measurements')
    unknown = pier_payload.keys() - OBSERVATION_BOOKING_NEED.keys()
    if unknown:
        raise Rejected('unsupported-pier-measurement', 'unrecognized measures: ' + ', '.join(sorted(unknown)))
    return {name: finite(value, name, maximum=OBSERVATION_BOOKING_NEED[name][0])
            for name, value in pier_payload.items()}
