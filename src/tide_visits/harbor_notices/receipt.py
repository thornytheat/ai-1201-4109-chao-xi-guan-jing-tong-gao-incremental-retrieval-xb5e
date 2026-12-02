from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json

from ..contracts import Rejected, encode
from .contracts import HarborNotices, SUBJECT_FIELD


def title_row(item):
    return {SUBJECT_FIELD: item.key, 'bulletin_heading': item.boardwalk_bulletin['bulletin_heading'], 'row_version': item.boardwalk_bulletin['_revision'],
            'recall_channels': list(item.pier_channels), 'order_score': item.pier_signals['index_priority_score']}


def cash(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def reconcile_reasons(pier_options, screened, pier_context, pier_selection):
    pier_rejections = Counter(screened.pier_rejections)
    pier_rejections.update(pier_context.held)
    pier_rejections.update(pier_selection.holds)
    if pier_options.malformed:
        pier_rejections['unindexable-label'] += pier_options.malformed
    return dict(sorted(pier_rejections.items()))


def pier_proof_marker(pier_match):
    return { 'context': pier_match.pier_signals['index_observation_mode'], 'checks': list(pier_match.pier_signals.get('checks', ())) }


def handoff_note(pier_edition, pier_query, items, pier_rejections):
    messages = pier_edition.pier_rules.get('index_handoff_directory', {})
    if not isinstance(messages, dict):
        raise Rejected('invalid-handoff-rules', 'handoff_messages must be an object')
    if items:
        return None
    action = None
    if pier_query.write_harbor_notices in messages:
        action = messages[pier_query.write_harbor_notices]
    else:
        for code, _ in Counter(pier_rejections).most_common():
            if code in messages:
                action = messages[code]
                break
    if action is None:
        action = messages.get('default')
    if action is None:
        return None
    if not isinstance(action, dict) or set(action) != {'team', 'action'} or any(
        not isinstance(value, str) or not 0 < len(value) < 200 for value in action.values()
    ):
        raise Rejected('invalid-handoff-rules', 'a handoff requires a team and action')
    return action


def pier_cursor_scope(pier_query, pier_edition):
    observation_booking_need = pier_query.observation_booking_need
    options = {key: value for key, value in observation_booking_need.options.items() if key != 'page'}
    return sha256(encode([pier_edition.pier_edition_id, pier_edition.pier_head_version, observation_booking_need.pier_as_of, observation_booking_need.actor.owner_key, pier_query.pier_terms,
                         pier_query.pier_area, observation_booking_need.limit, options]).encode()).hexdigest()[:24]


def next_key(key, scope):
    return urlsafe_b64encode(encode([key, scope]).encode()).decode().rstrip('=')


def pier_page_offset(pier_matches, cursor, scope):
    if cursor is None:
        return 0
    if not isinstance(cursor, str) or not 5 <= len(cursor) <= 260:
        raise Rejected('invalid-cursor', 'cursor must be the token returned by a matching list')
    try:
        decoded = json.loads(urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
    except (ValueError, UnicodeDecodeError) as exc:
        raise Rejected('invalid-cursor', 'cursor is malformed') from exc
    if not isinstance(decoded, list) or len(decoded) != 2 or decoded[1] != scope:
        raise Rejected('stale-cursor', 'cursor belongs to a different query or publication', 409)
    for pos, boardwalk_bulletin in enumerate(pier_matches):
        if boardwalk_bulletin.key == decoded[0]:
            return pos + 1
    raise Rejected('stale-cursor', 'cursor no longer refers to an ordered result', 409)


def format_harbor_notices(pier_selection, pier_query, pier_edition):
    results = pier_selection.found
    scope = pier_cursor_scope(pier_query, pier_edition)
    start = pier_page_offset(results, pier_query.observation_booking_need.options.get('page'), scope)
    pier_window = results[start:start + pier_query.observation_booking_need.limit]
    lookup_pier_release = []
    for item in pier_window:
        deadline = min(item.boardwalk_bulletin['boardwalk_bulletin_live_until'], item.pier_signals.get('expires', item.boardwalk_bulletin['boardwalk_bulletin_live_until']))
        pier_response = title_row(item) | pier_proof_marker(item) | {'available_until': deadline, 'area': item.boardwalk_bulletin['area']}
        if 'issuing_pier' in item.boardwalk_bulletin:
            pier_response['reference'] = item.boardwalk_bulletin['issuing_pier']
        if 'distance' in item.pier_signals:
            pier_response['walk_m'] = item.pier_signals['distance']
        lookup_pier_release.append(pier_response)
    pier_token = next_key(pier_window[-1].key, scope) if pier_window and start + len(pier_window) < len(results) else None
    return HarborNotices(lookup_pier_release, {'next_page': pier_token, 'ordered_total': len(results)})


def document_pier_evidence(records, selected):
    decisions = {pier_match.key: pier_match for pier_match in selected}
    for item in records:
        handle = item[SUBJECT_FIELD]
        pier_verified = decisions.get(handle)
        if pier_verified is None:
            raise Rejected('unknown-pier-decision', 'a receipt refers to a record outside the selected set', 500)
        lineage = pier_verified.pier_signals.get('boardwalk_bulletin_evidence', [])
        value = pier_verified.pier_signals.get('headroom_per_booking_group_cm')
        if value is None:
            continue
        pier_version = pier_verified.pier_signals['index_rules_release']
        item['pier_context'] = {
            'headroom_per_booking_group_cm': value, 'unit': pier_verified.pier_signals['index_measure_unit'],
            'rules_revision': pier_version, 'source_observations': lineage,
        }


def plan_observation_report(pier_docket, pier_selection, pier_query, pier_edition):
    selected = {pier_match.key: pier_match for pier_match in pier_selection.found}
    chronology = []
    for notice in pier_docket.items:
        bulletin = selected[notice[SUBJECT_FIELD]]
        chronology.append({'notice': bulletin.key, 'authority_ref': bulletin.boardwalk_bulletin['issuing_pier'],
                           'issue_sequence': bulletin.boardwalk_bulletin['bulletin_sequence'],
                           'checked_until': bulletin.pier_signals['expires'], 'publication': pier_edition.pier_edition_id})
    return {'notice_edition': pier_edition.pier_edition_id, 'notice_order': chronology,
            'as_of_bay': pier_query.pier_area, 'next_notice_check': min((boardwalk_bulletin['checked_until'] for boardwalk_bulletin in chronology), default=None)}



def pier_release_consistency(items, pier_edition_id):
    superseded = []
    for item in items:
        updated = item['row_version']
        if updated > pier_edition_id:
            raise Rejected('future-receipt-row', 'a result cannot refer to a row from a future publication', 500)
        if updated < pier_edition_id:
            superseded.append(item[SUBJECT_FIELD])
    return {'unchanged_pier_keys': sorted(superseded), 'last_rule_release': pier_edition_id}
