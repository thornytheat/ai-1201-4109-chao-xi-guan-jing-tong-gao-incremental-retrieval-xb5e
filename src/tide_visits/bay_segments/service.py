from collections import Counter

from .contracts import BoardwalkBulletinScreening
from .conditions import check_pier_eligibility 


def visible_boardwalk_bulletins(pier_edition, pier_query):
    return pier_edition.boardwalk_bulletin_records, {}


def review_pier_match(pier_match, pier_query, pier_rules):
    return check_pier_eligibility(pier_match.boardwalk_bulletin, pier_query, pier_rules)


def screen_boardwalk_bulletins(pier_matches, pier_query, pier_rules):
    pier_rejections = Counter()
    pier_eligible_pool = []
    for pier_match in pier_matches:
        pier_verdict = review_pier_match(pier_match, pier_query, pier_rules)
        if pier_verdict.usable:
            pier_eligible_pool.append(pier_match.enrich(index_clearance_quantity=pier_verdict.quantity, checks=pier_verdict.details))
        else:
            pier_rejections[pier_verdict.code] += 1
    return BoardwalkBulletinScreening(tuple(pier_eligible_pool), dict(pier_rejections))


def pier_eligibility_summary(pier_result):
    return {'eligible': len(pier_result.pier_eligible), 'excluded': sum(pier_result.pier_rejections.values()),
            'reason_codes': tuple(sorted(pier_result.pier_rejections))}
