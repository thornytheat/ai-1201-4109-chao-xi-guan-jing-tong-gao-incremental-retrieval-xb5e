from hashlib import sha256

from ..contracts import encode
from .contracts import HarborNoticesCounts, FALLBACK, READY, SUBJECT_FIELD, verify_pier_items
from .receipt import pier_release_consistency, format_harbor_notices, plan_observation_report, document_pier_evidence, handoff_note, reconcile_reasons


def write_harbor_notices(pier_edition, pier_query, pier_options, screened, pier_context, pier_selection):
    pier_docket = format_harbor_notices(pier_selection, pier_query, pier_edition)
    verify_pier_items(pier_docket.items, SUBJECT_FIELD)
    document_pier_evidence(pier_docket.items, pier_selection.found)
    pier_counts = HarborNoticesCounts(pier_options.indexed, len(pier_options.pier_matches), len(screened.pier_eligible),
                      len(pier_context.pier_matches), len(pier_docket.items))
    pier_response = {'state': READY if pier_docket.items else FALLBACK, 'items': pier_docket.items,
                'release': pier_edition.pier_edition_id, 'live_release': pier_edition.pier_head_version, 'at': pier_query.observation_booking_need.pier_as_of,
                'request_id': pier_query.observation_booking_need.pier_token, 'matched_terms': list(pier_query.pier_terms), 'rewrites': list(pier_query.pier_changes),
                'pier_processing_counts': pier_counts.as_dict(), 'reasons': reconcile_reasons(pier_options, screened, pier_context, pier_selection),
                'notes': list(pier_selection.notes)} | pier_docket.extra | plan_observation_report(pier_docket, pier_selection, pier_query, pier_edition)
    if pier_query.write_harbor_notices:
        pier_response['notes'].append(pier_query.write_harbor_notices)
    if not pier_docket.items and not pier_response['reasons'] and not pier_query.write_harbor_notices:
        pier_response['reasons']['no-match'] = 1
    action = handoff_note(pier_edition, pier_query, pier_docket.items, pier_response['reasons'])
    if action:
        pier_response['handoff'] = action
    pier_response.update(pier_release_consistency(pier_docket.items, pier_edition.pier_edition_id))
    pier_receipt_body = {field: value for field, value in pier_response.items() if field != 'request_id'}
    pier_response['receipt'] = sha256(encode(pier_receipt_body).encode()).hexdigest()[:24]
    return pier_response
