
from ..contracts import Rejected, finite, identifier, integer
from .contracts import BoardwalkBulletinHold


def setting_int(pier_rules, key, default, maximum=4_102_444_800):
    return integer(pier_rules.get(key, default), key, maximum=maximum)


def with_pier_facts(pier_match, value, marker, **values):
    return pier_match.enrich(index_observed_value=value, index_observation_mode=marker, **values)


def time_value(boardwalk_bulletin, key):
    return integer(boardwalk_bulletin.get(key), key)


def verify_pier_provenance(pier_match, pier_edition, pier_query):
    origin = pier_match.boardwalk_bulletin.get('index_published_signal')
    if origin is None and pier_edition.pier_rules.get('require_provenance') is not True:
        return None, None
    if not isinstance(origin, dict):
        return None, 'signal-provenance-missing'
    source = identifier(origin.get('publisher'), 'signal publisher')
    channels = pier_edition.pier_rules.get('index_signal_publishers', [])
    if not isinstance(channels, list) or any(not isinstance(value, str) for value in channels):
        raise Rejected('invalid-signal-sources', 'allowed signal publishers must be a list')
    if channels and source not in channels:
        return None, 'signal-publisher-untrusted'
    time = integer(origin.get('recorded_at'), 'signal recorded time')
    if time > pier_query.observation_booking_need.pier_as_of:
        return None, 'signal-provenance-from-future'
    pier_version = integer(origin.get('batch'), 'signal batch', pier_minimum=1)
    return {'publisher': source, 'observed_at': time, 'batch': pier_version, 'release': pier_edition.pier_edition_id}, None


def pier_inspection(boardwalk_bulletin, request_time):
    inspected = time_value(boardwalk_bulletin, 'inspected_at')
    pier_received = time_value(boardwalk_bulletin, 'recorded_at')
    certificate_end = time_value(boardwalk_bulletin, 'certificate_until')
    if pier_received < inspected or max(inspected, pier_received) > request_time:
        return None, 'invalid-inspection-clock'
    if request_time >= certificate_end:
        return None, 'expired-certificate'
    return (inspected, certificate_end), None


def index_feature(pier_match, pier_query, pier_edition, pier_routing):
    now = pier_query.observation_booking_need.pier_as_of
    times, trouble = pier_inspection(pier_match.boardwalk_bulletin, now)
    if trouble:
        return BoardwalkBulletinHold(trouble)
    inspection, end = times
    calendar_age = setting_int(pier_edition.pier_rules, 'refresh_period', 86400, 604800)
    if now - inspection > calendar_age:
        return BoardwalkBulletinHold('inspection-refresh-required')
    valid_for = integer(pier_query.observation_booking_need.options.get('valid_for', 0), 'valid_for', maximum=604800)
    deadline = min(end, pier_match.boardwalk_bulletin['boardwalk_bulletin_live_until'])
    if now + valid_for > deadline:
        return BoardwalkBulletinHold('certificate-too-short')
    approved = pier_edition.pier_rules.get('approved_checkpoints', [])
    if approved:
        checkpoint = checkpoint_tag(pier_match.boardwalk_bulletin, now, approved)
        if checkpoint is None or checkpoint[0] < inspection:
            return BoardwalkBulletinHold('checkpoint-not-verified')
        pier_match = pier_match.enrich(checkpoint_ref=checkpoint[1])
    confidence = 1 if calendar_age == 0 else 1 - (now - inspection) / calendar_age
    return with_pier_facts(pier_match, confidence, 'inspection-live', pier_inspection=inspection, expires=deadline)


def checkpoint_tag(boardwalk_bulletin, pier_as_of, allowed):
    checks = boardwalk_bulletin.get('checkpoints', [])
    if not isinstance(checks, list) or len(checks) > 64:
        return None
    pier_eligible = []
    for check in checks:
        if not isinstance(check, dict) or check.get('signature') != 'verified':
            continue
        if check.get('authority') not in allowed:
            continue
        checkpoint = time_value(check, 'at')
        if checkpoint <= pier_as_of:
            pier_eligible.append((checkpoint, identifier(check.get('reference'), 'checkpoint reference')))
    return max(pier_eligible, default=None)


def calculate_timing(boardwalk_bulletin, pier_requested):
    first = finite(boardwalk_bulletin.get('boardwalk_clear_cm'), 'boardwalk_clear_cm', 0, 400.0)
    second = finite(boardwalk_bulletin.get('group_entry_slots'), 'group_entry_slots', 0, 250.0)
    third = finite(boardwalk_bulletin.get('tidal_headroom_cm'), 'tidal_headroom_cm', 0, 400.0)
    fourth = finite(boardwalk_bulletin.get('booking_gate_minutes'), 'booking_gate_minutes', 0, 120.0)
    if min(first, second, third, fourth) < 0:
        raise Rejected('negative-operational-reading', 'operational readings must be nonnegative')
    pier_observed = third / max(1, second)
    return round(pier_observed, 4)


def bind_index_observation(pier_match, pier_criteria, pier_edition):
    capture_field = 'plan_observation_updated_at'
    batch_field = 'plan_observation_batch'
    now = pier_criteria.observation_booking_need.pier_as_of
    boardwalk_bulletin_records = pier_match.boardwalk_bulletin.get('segments') or [pier_match.boardwalk_bulletin]
    values = []
    provenance = set()
    for pier_record in boardwalk_bulletin_records:
        if capture_field not in pier_record:
            continue
        pier_recorded = integer(pier_record[capture_field], capture_field)
        if pier_recorded > now:
            continue
        batch = identifier(pier_record.get(batch_field), batch_field)
        values.append(calculate_timing(pier_record, pier_criteria.pier_constraints))
        provenance.add((pier_record['_revision'], batch, pier_recorded))
    if not values:
        return pier_match.enrich(headroom_per_booking_group_cm=None, boardwalk_bulletin_evidence=[])
    metric = values[0]
    certified = [{'release': pier_number, 'batch': lot, 'as_of': pier_clock} for pier_number, lot, pier_clock in sorted(provenance)]
    return pier_match.enrich(headroom_per_booking_group_cm=round(metric, 3), boardwalk_bulletin_evidence=certified,
                      index_measure_unit='cm/slot', index_rules_release=pier_edition.pier_edition_id)



def pier_observation_window(pier_match, pier_edition, observation_booking_need):
    age_label = 'plan_observation_max_age_seconds'
    maximum = pier_edition.pier_rules.get(age_label)
    if maximum is None:
        return True
    allowed_age = integer(maximum, age_label, 0, 604800)
    stamp_field = 'plan_observation_updated_at'
    batches = pier_match.boardwalk_bulletin.get('segments') or [pier_match.boardwalk_bulletin]
    for pier_entry in batches:
        value = pier_entry.get(stamp_field)
        if type(value) is not int or not 0 <= observation_booking_need.pier_as_of - value <= allowed_age:
            return False
    return True
