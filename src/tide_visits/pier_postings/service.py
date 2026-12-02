from .contracts import BoardwalkBulletinRecall, BoardwalkBulletinIndex, checked_pier_matches, index_boardwalk_bulletin as index_boardwalk_bulletin, permitted_sources
from .matching import pier_field_presence, cap, find_boardwalk_bulletins, boardwalk_bulletin_sources


def retrieve_boardwalk_bulletins(pier_criteria, pier_edition, visible_boardwalk_bulletins):
    pier_scope = permitted_sources(visible_boardwalk_bulletins, pier_criteria, pier_edition.pier_rules)
    pier_options = boardwalk_bulletin_sources(pier_scope, pier_criteria.observation_booking_need, pier_edition.pier_rules)
    pier_index = BoardwalkBulletinIndex.pier_scope(pier_field_presence(pier_options, pier_criteria.observation_booking_need), pier_edition.postings)
    if pier_criteria.write_harbor_notices:
        return BoardwalkBulletinRecall((), len(pier_index.boardwalk_bulletin_records), pier_index.bad)
    pier_options = find_boardwalk_bulletins(pier_criteria, pier_index, pier_edition.pier_rules)
    pier_verified = tuple(checked_pier_matches(pier_options))
    return BoardwalkBulletinRecall(pier_verified[:cap(pier_edition.pier_rules)], len(pier_index.boardwalk_bulletin_records), pier_index.bad)
