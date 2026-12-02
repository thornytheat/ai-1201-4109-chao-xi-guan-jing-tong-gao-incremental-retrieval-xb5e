from collections import Counter

from ..contracts import Rejected
from .contracts import BoardwalkBulletinSelection
from .selection import pier_timing_eligible, pier_readiness_threshold, pier_relevance_floor, select_pier_matches, validate_pier_score, tie_policy, pier_unique_matches, plan_observation_priority


def order_pier_matches(pier_context, pier_query, pier_rules):
    valid = []
    pier_omitted = Counter()
    pier_threshold = pier_relevance_floor(pier_query, pier_rules)
    clearance = pier_readiness_threshold(pier_query.observation_booking_need.options)
    for pier_match in pier_unique_matches(pier_context.pier_matches):
        write_harbor_notices = validate_pier_score(pier_match)
        if write_harbor_notices:
            pier_omitted[write_harbor_notices] += 1
        elif not pier_timing_eligible(pier_match, pier_query):
            pier_omitted['older-than-requested-observation'] += 1
        elif clearance is not None and (pier_match.pier_signals.get('index_clearance_quantity') or 0) < clearance:
            pier_omitted['requested-clearance-unavailable'] += 1
        elif pier_match.pier_score < pier_threshold:
            pier_omitted['insufficient-relevance'] += 1
        else:
            pier_option = plan_observation_priority(pier_match, pier_query, pier_rules)
            if pier_option.pier_signals.get('pier_outside_preference'):
                pier_omitted['pier-request-preference'] += 1
            else:
                valid.append(pier_option)
    limit = 300
    if not valid:
        return BoardwalkBulletinSelection((), dict(pier_omitted), ('no-eligible-candidates',), pier_context.pier_decision)
    pier_outcome = select_pier_matches(valid, pier_query, pier_rules, pier_context.pier_decision, limit)
    pier_priority = tie_policy(pier_query, pier_rules)
    found = pier_outcome.found
    if pier_priority == 'freshest' and len(found) > 1 and len({pier_match.pier_signals['index_priority_score'] for pier_match in found}) == 1:
        found = tuple(sorted(found, key=lambda pier_match: (-pier_match.boardwalk_bulletin['_revision'], pier_match.key)))
    returned = {pier_match.key for pier_match in found}
    pier_eligible = {pier_match.key for pier_match in valid}
    if len(returned) != len(pier_outcome.found) or len(returned) > limit or not returned <= pier_eligible:
        raise Rejected('invalid-selection-set', 'selection violated uniqueness, capacity or eligibility', 500)
    pier_omitted.update(pier_outcome.holds)
    return BoardwalkBulletinSelection(found, dict(pier_omitted), pier_outcome.notes, pier_outcome.route)
