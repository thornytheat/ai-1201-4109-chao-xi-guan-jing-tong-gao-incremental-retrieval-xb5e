from collections import defaultdict
from math import log1p

from ..contracts import BoardwalkBulletinMatch, Rejected, finite, words
from .contracts import pier_terms


def cap(rules):
    value = rules.get('recall_limit', 100)
    if type(value) is not int or not 1 <= value <= 300:
        raise Rejected('invalid-recall-limit', 'recall_limit must be between 1 and 300')
    return value


def ordered(values):
    return sorted(values, key=lambda pier_option: (-pier_option.pier_score, pier_option.key))


def minimum_coverage(size, rules):
    ratio = finite(rules.get('minimum_coverage', 0.45), 'minimum_coverage', 0.01, 1.0)
    return max(1, int(size * ratio + 0.99999999))


def pier_phrase_exclusions(pier_query, candidate_words):
    raw = pier_query.observation_booking_need.options.get('exclude_terms', [])
    pier_blocked = {word for phrase in words(raw, 'exclude_terms') for word in pier_terms(phrase)}
    return bool(pier_blocked & set(candidate_words))


def lexical_scores(pier_query_value, pier_index, pier_rules):
    if not pier_index.boardwalk_bulletin_records:
        return {}
    total = len(pier_index.boardwalk_bulletin_records)
    mean = max(1, sum(pier_index.lengths.values()) / total)
    pier_matches = defaultdict(dict)
    for word in pier_query_value:
        occurrences = pier_index.pier_terms.get(word, {})
        if not occurrences:
            continue
        idf = log1p((total - len(occurrences) + 0.5) / (len(occurrences) + 0.5))
        for key, count in occurrences.items():
            normalization = 1.2 * (0.25 + 0.75 * pier_index.lengths[key] / mean)
            pier_matches[key][word] = idf * count * 2.2 / (count + normalization)
    needed = minimum_coverage(len(pier_query_value), pier_rules)
    return {key: sum(values.values()) for key, values in pier_matches.items() if len(values) >= needed}


def find_boardwalk_bulletins(pier_query, pier_index, pier_rules):
    exact = lexical_scores(pier_query.pier_terms, pier_index, pier_rules)
    prefix = pier_query.observation_booking_need.options.get('prefix', False)
    if type(prefix) is not bool:
        raise Rejected('invalid-prefix', 'prefix must be boolean')
    extra = defaultdict(float)
    if prefix and pier_query.pier_terms and len(pier_query.pier_terms[-1]) >= 4:
        stem = pier_query.pier_terms[-1]
        for term in sorted(pier_index.pier_terms):
            if term != stem and term.startswith(stem):
                for key in pier_index.pier_terms[term]:
                    if all(key in pier_index.pier_terms.get(word, {}) for word in pier_query.pier_terms[:-1]):
                        extra[key] = max(extra[key], 0.35 * len(stem) / len(term))
    pier_result = []
    phrase = ' '.join(pier_query.pier_terms)
    for key in exact.keys() | extra.keys():
        boardwalk_bulletin = pier_index.boardwalk_bulletin_records[key]
        bonus = 0.25 if phrase in ' '.join(pier_terms(boardwalk_bulletin['bulletin_heading'])) else 0
        routes = tuple(name for name, pier_head in (('text', key in exact), ('prefix', key in extra)) if pier_head)
        pier_result.append(BoardwalkBulletinMatch(boardwalk_bulletin, exact.get(key, 0) + extra.get(key, 0) + bonus, routes))
    return ordered(pier_result)


def boardwalk_bulletin_sources(boardwalk_bulletin_records, request, rules):
    choices = request.options.get('bay_sector_filter', [])
    if not isinstance(choices, list) or any(not isinstance(value, str) for value in choices):
        raise Rejected('invalid-pier-origin', 'origin selection must be a list of codes')
    stations = rules.get('plan_observation_stations', [])
    permitted = rules.get('plan_observation_sources', [])
    if not isinstance(stations, list) or not isinstance(permitted, list):
        raise Rejected('invalid-pier-provenance', 'publication must register its sources')
    if choices and not set(choices) <= set(stations):
        raise Rejected('unregistered-pier-origin', 'the selected origin is outside current coverage')
    if not choices and not permitted:
        return boardwalk_bulletin_records
    return tuple(item for item in boardwalk_bulletin_records
                 if (not choices or item.get('bay_sector') in choices)
                 and (not permitted or item.get('bulletin_series') in permitted))



def pier_field_presence(records, input):
    pier_requested = input.options.get('pier_required_fields', [])
    if not isinstance(pier_requested, list) or len(pier_requested) > 8 or any(not isinstance(key, str) for key in pier_requested):
        raise Rejected('invalid-required-fields', 'required_fields needs up to eight names')
    required = frozenset(pier_requested)
    if not required:
        return records
    supported = frozenset(('boardwalk_clear_cm', 'group_entry_slots', 'tidal_headroom_cm', 'booking_gate_minutes'))
    if not required <= supported:
        raise Rejected('invalid-required-fields', 'only known operational fields can be required')
    return tuple(boardwalk_bulletin for boardwalk_bulletin in records if all(boardwalk_bulletin.get(key) is not None for key in required))
