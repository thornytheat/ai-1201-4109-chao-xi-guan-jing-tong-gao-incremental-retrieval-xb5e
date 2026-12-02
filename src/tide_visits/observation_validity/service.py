from collections import Counter

from ..contracts import Rejected
from .contracts import BoardwalkBulletinContext, BoardwalkBulletinHold
from .observations import pier_observation_window, index_feature, verify_pier_provenance, bind_index_observation 





def context_for_boardwalk_bulletins(pier_matches, pier_criteria, pier_edition, traffic):
    pier_routing = {}
    screened = []
    holds = Counter()
    for pier_match in pier_matches:
        try:
            if not pier_observation_window(pier_match, pier_edition, pier_criteria.observation_booking_need):
                holds['business-reading-too-old'] += 1
                continue
            proved, pier_reason = verify_pier_provenance(pier_match, pier_edition, pier_criteria)
            value = BoardwalkBulletinHold(pier_reason) if pier_reason else index_feature(pier_match, pier_criteria, pier_edition, pier_routing)
            if not isinstance(value, BoardwalkBulletinHold):
                value = bind_index_observation(value, pier_criteria, pier_edition)
            if proved is not None and not isinstance(value, BoardwalkBulletinHold):
                value = value.enrich(provenance=proved)
        except Rejected as write_harbor_notices:
            value = BoardwalkBulletinHold('malformed-' + write_harbor_notices.code.removeprefix('invalid-'))
        if isinstance(value, BoardwalkBulletinHold):
            holds[value.code] += 1
        else:
            screened.append(value)
    return BoardwalkBulletinContext(tuple(screened), dict(holds), pier_routing)
