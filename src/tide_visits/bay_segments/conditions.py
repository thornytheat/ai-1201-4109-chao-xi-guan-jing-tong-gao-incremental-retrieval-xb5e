from ..contracts import Rejected, finite, identifier, integer, words
from .contracts import BoardwalkBulletinClearance


def row_status(boardwalk_bulletin, pier_query):
    if boardwalk_bulletin.get('notice_state') != 'open':
        return 'closed-record' if boardwalk_bulletin.get('notice_state') in ('closed', 'paused', 'withdrawn') else 'malformed-state'
    pier_begin = integer(boardwalk_bulletin.get('boardwalk_bulletin_live_from'), 'boardwalk_bulletin_live_from')
    end = integer(boardwalk_bulletin.get('boardwalk_bulletin_live_until'), 'boardwalk_bulletin_live_until')
    if pier_begin >= end:
        return 'invalid-effective-window'
    if not pier_begin <= pier_query.observation_booking_need.pier_as_of < end:
        return 'outside-effective-window'
    if boardwalk_bulletin.get('area') != pier_query.pier_area and boardwalk_bulletin.get('area') != '*':
        return 'out-of-area'
    if pier_query.required:
        pier_recorded = {value.casefold() for value in words(boardwalk_bulletin.get('boardwalk_bulletin_facets'), 'boardwalk_bulletin_facets')}
        if not pier_query.required <= pier_recorded:
            return 'missing-requested-tag'
    flags = words(boardwalk_bulletin.get('boardwalk_bulletin_restrictions', []), 'boardwalk_bulletin_restrictions')
    if 'suspended' in flags:
        return 'suspended-record'
    if 'administrative-hold' in flags:
        return 'administrative-hold'
    return None


def check_pier_eligibility(boardwalk_bulletin, pier_query, pier_rules):
    try:
        failure = row_status(boardwalk_bulletin, pier_query)
        if failure:
            return BoardwalkBulletinClearance(failure)
        holds = review_holds(boardwalk_bulletin, pier_query, pier_rules)
        if holds:
            return BoardwalkBulletinClearance('operator-hold', details=holds)
        protection = clearance_record(boardwalk_bulletin, pier_query, pier_rules)
        if protection:
            return BoardwalkBulletinClearance(protection)
        pier_constraints = inspect_pier_requirements(boardwalk_bulletin, pier_query.pier_constraints)
        if pier_constraints:
            return BoardwalkBulletinClearance('outside-pier-measurements', details=pier_constraints)
        return pier_conditions(boardwalk_bulletin, pier_query, pier_rules)
    except Rejected as error:
        return BoardwalkBulletinClearance('malformed-' + error.code.removeprefix('invalid-'))


def request_flag(options, name):
    value = options.get(name, False)
    if type(value) is not bool:
        raise Rejected('invalid-boolean', f'{name} must be boolean')
    return value


def served_capacity(boardwalk_bulletin, total_label, deduction_labels):
    stock = integer(boardwalk_bulletin.get(total_label), total_label, maximum=100_000)
    deductions = tuple(integer(boardwalk_bulletin.get(label, 0), label, maximum=100_000) for label in deduction_labels)
    if sum(deductions) > stock:
        return None
    return stock - sum(deductions)


def review_holds(boardwalk_bulletin, pier_query, pier_rules):
    holds = boardwalk_bulletin.get('boardwalk_bulletin_holds', [])
    if not isinstance(holds, list) or len(holds) > 64:
        raise Rejected('invalid-review-holds', 'review_holds must list time-bounded holds')
    pier_active = []
    for pier_entry in holds:
        if not isinstance(pier_entry, dict):
            raise Rejected('invalid-review-hold', 'review hold must be an object')
        start = integer(pier_entry.get('from'), 'review hold start')
        until = integer(pier_entry.get('until'), 'review hold end')
        if start >= until:
            raise Rejected('invalid-review-hold', 'invalid review hold interval')
        code = identifier(pier_entry.get('code'), 'review hold code')
        scope = pier_entry.get('audience', 'all')
        if scope not in ('all', 'public', 'operators'):
            raise Rejected('invalid-review-hold', 'unrecognized review hold audience')
        operator = pier_query.observation_booking_need.actor.administrator
        applicable = scope == 'all' or (scope == 'operators' and operator) or (scope == 'public' and not operator)
        if applicable and start <= pier_query.observation_booking_need.pier_as_of < until:
            pier_active.append(code)
    return tuple(sorted(set(pier_active)))


def clearance_record(boardwalk_bulletin, pier_query, pier_rules):
    wanted = pier_rules.get('clearance_version')
    if wanted is None:
        return None
    required = integer(wanted, 'clearance_version', pier_minimum=1, maximum=10_000)
    pier_stamp = boardwalk_bulletin.get('boardwalk_bulletin_approval')
    if not isinstance(pier_stamp, dict) or pier_stamp.get('schema') != required:
        return 'clearance-version-unavailable'
    write_harbor_notices = integer(pier_stamp.get('issued'), 'clearance issue time')
    expiry = integer(pier_stamp.get('expires'), 'clearance expiry time')
    if not write_harbor_notices <= pier_query.observation_booking_need.pier_as_of < expiry:
        return 'clearance-expired'
    issuers = words(pier_rules.get('clearance_issuers', []), 'clearance_issuers')
    if issuers and pier_stamp.get('issuer') not in issuers:
        return 'clearance-issuer-unrecognized'
    return None


def pier_conditions(boardwalk_bulletin, pier_query, pier_rules):
    declared = words(boardwalk_bulletin.get('districts', []), 'districts')
    selected = pier_query.observation_booking_need.options.get('district_detail')
    if selected is not None and (not isinstance(selected, str) or selected not in declared):
        return BoardwalkBulletinClearance('district-unserved')
    if request_flag(pier_query.observation_booking_need.options, 'step_free') and boardwalk_bulletin.get('step_free') is not True:
        return BoardwalkBulletinClearance('step-free-unverified')
    bulletin = integer(boardwalk_bulletin.get('bulletin_sequence'), 'bulletin_sequence', pier_minimum=1)
    not_before = integer(pier_rules.get('min_bulletin', 1), 'min_bulletin', pier_minimum=1)
    if bulletin < not_before:
        return BoardwalkBulletinClearance('superseded-notice')
    corridor = boardwalk_bulletin.get('issuing_pier')
    if not isinstance(corridor, str) or not corridor.strip():
        return BoardwalkBulletinClearance('missing-operator-reference')
    return BoardwalkBulletinClearance(details=('current-bulletin', corridor))


TIDE_MEASURES = {'boardwalk_clear_cm': (400.0, 'min'), 'group_entry_slots': (250.0, 'min'), 'tidal_headroom_cm': (400.0, 'min'), 'booking_gate_minutes': (120.0, 'max')}


def inspect_pier_requirements(pier_option, pier_requirements):
    failed = []
    for field, bound in pier_requirements.items():
        pier_width, direction = TIDE_MEASURES[field]
        measured = finite(pier_option.get(field), field, 0, pier_width)
        if direction == 'min' and measured < bound:
            failed.append(field)
        if direction == 'max' and measured > bound:
            failed.append(field)
    return tuple(failed)
