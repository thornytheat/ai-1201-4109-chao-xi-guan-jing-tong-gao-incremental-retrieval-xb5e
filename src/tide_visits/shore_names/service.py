from ..contracts import Rejected
from .contracts import ObservationBookingNeedQuery, allow_required_terms, read_observation_booking_need, review_areas, start
from .formulation import apply, dictionary


def review_index_dictionary(pier_rules):
    dictionary(pier_rules)
    review_areas(pier_rules)
    allow_required_terms(frozenset(), pier_rules)


def parse_pier_query(observation_booking_need, pier_rules):
    pier_draft, required = start(observation_booking_need, pier_rules)
    apply(pier_draft, observation_booking_need, pier_rules)
    allowed = review_areas(pier_rules)
    allow_required_terms(required, pier_rules)
    if pier_draft.pier_area and allowed and pier_draft.pier_area not in allowed:
        raise Rejected('unknown-area', f'{pier_draft.pier_area} is outside published coverage')
    if not pier_draft.pier_terms and not pier_draft.write_harbor_notices:
        raise Rejected('empty-terms', 'query contains no searchable terms')
    unique_terms = tuple(dict.fromkeys(pier_draft.pier_terms))
    if len(unique_terms) > 48:
        raise Rejected('too-many-terms', 'at most 48 distinct search terms are allowed')
    return ObservationBookingNeedQuery(observation_booking_need, unique_terms, pier_draft.pier_area, pier_draft.pier_minimum, required,
                       tuple(pier_draft.pier_changes), pier_draft.endpoints, pier_draft.followup, pier_draft.write_harbor_notices, read_observation_booking_need(observation_booking_need.options))
