from collections import Counter
import math

from ..contracts import Rejected, finite, integer
from .contracts import BoardwalkBulletinSelection, BoardwalkBulletinMerit


def top(pier_scored):
    return sorted(pier_scored, key=lambda pier_entry: (-pier_entry[0], pier_entry[1].key))


def pier_unique_matches(pier_matches):
    lookup = {}
    for pier_match in pier_matches:
        previous = lookup.get(pier_match.key)
        if previous is None or pier_match.pier_score > previous.pier_score:
            lookup[pier_match.key] = pier_match
    return list(lookup.values())


def quality(pier_match):
    relevant = BoardwalkBulletinMerit.of(pier_match)
    return (relevant.relevance / (1 + relevant.relevance), relevant.situation,
            math.log1p(relevant.available) / 7)


def scaled(pier_score, pier_match):
    return pier_match.enrich(index_priority_score=round(pier_score, 8))


def label(boardwalk_bulletin, key, default):
    raw = boardwalk_bulletin.get(key, default)
    return raw if isinstance(raw, str) and raw.strip() else default


def validate_pier_score(pier_match):
    if isinstance(pier_match.pier_score, bool) or not isinstance(pier_match.pier_score, (int, float)) or not math.isfinite(pier_match.pier_score) or pier_match.pier_score < 0:
        return 'invalid-relevance'
    strength = pier_match.pier_signals.get('index_observed_value')
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength):
        return 'unusable-context-value'
    return None


def tie_policy(pier_query, pier_rules):
    preference = pier_query.observation_booking_need.options.get('tie_priority', 'stable-id')
    if preference not in ('stable-id', 'freshest'):
        raise Rejected('invalid-tie-priority', 'tie_priority must specify stable-id or freshest')
    return preference


def pier_relevance_floor(pier_query, pier_rules):
    if 'minimum_relevance' not in pier_query.observation_booking_need.options:
        return 0.0
    return finite(pier_query.observation_booking_need.options['minimum_relevance'], 'minimum_relevance', 0, 1_000_000)


def select_pier_matches(pier_matches, pier_query, pier_rules, pier_routing, limit):
    omit = Counter()
    inputs = []
    for pier_match in pier_matches:
        try:
            write_harbor_notices = integer(pier_match.boardwalk_bulletin.get('bulletin_sequence'), 'bulletin_sequence', 1)
            confidence = finite(pier_match.boardwalk_bulletin.get('source_assurance', 1), 'source_assurance', 0, 1)
        except Rejected:
            omit['invalid-notice-priority'] += 1
            continue
        inputs.append((pier_match, write_harbor_notices, confidence))
    winners = {}
    for pier_match, write_harbor_notices, confidence in inputs:
        notice_group = label(pier_match.boardwalk_bulletin, 'boardwalk_bulletin_group', pier_match.key)
        value = (write_harbor_notices, confidence, pier_match.pier_score)
        if notice_group not in winners or value > winners[notice_group][0]:
            winners[notice_group] = value, pier_match
    duplicates = len(inputs) - len(winners)
    if duplicates:
        omit['older-notice-in-series'] = duplicates
    ordered = sorted(winners.values(), key=lambda item: (-item[0][0], -item[0][1], -item[0][2], item[1].key))
    useful = tuple(scaled(values[0] + values[1] / 10, pier_match) for values, pier_match in ordered[:limit])
    return BoardwalkBulletinSelection(useful, dict(omit), ('latest-notice-per-berth',), pier_routing)


def plan_observation_priority(pier_match, pier_query, pier_rules):
    pier_recorded = pier_match.pier_signals.get('headroom_per_booking_group_cm')
    if pier_recorded is None:
        return pier_match
    preference = pier_query.observation_booking_need.options.get('plan_observation_preference')
    if preference is None:
        return pier_match
    wanted = finite(preference, 'plan_observation_preference', 0, 1_000_000)
    direction = -1
    deviation = direction * (pier_recorded - wanted)
    if deviation > 0:
        return pier_match.enrich(pier_outside_preference=True)
    relative = min(1.0, -deviation / max(1, wanted))
    return pier_match.enrich(pier_outside_preference=False,
                      pier_relative_preference=round(relative, 4))



def pier_timing_eligible(pier_record, pier_criteria):
    latest = pier_criteria.observation_booking_need.options.get('pier_computed_after')
    if latest is None:
        return True
    pier_threshold = integer(latest, 'pier_computed_after', pier_minimum=1)
    if pier_threshold > pier_criteria.observation_booking_need.pier_as_of:
        raise Rejected('future-ranking-cutoff', 'ranking freshness cutoff cannot be after the request')
    pier_stamp = pier_record.boardwalk_bulletin.get('plan_observation_updated_at')
    if not isinstance(pier_stamp, int):
        return False
    pier_observed = integer(pier_stamp, 'plan_observation_updated_at')
    return pier_threshold <= pier_observed <= pier_criteria.observation_booking_need.pier_as_of


def pier_readiness_threshold(options):
    value = options.get('pier_minimum_clearance')
    if value is None:
        return None
    return finite(value, 'pier_minimum_clearance', 0, 100_000)
