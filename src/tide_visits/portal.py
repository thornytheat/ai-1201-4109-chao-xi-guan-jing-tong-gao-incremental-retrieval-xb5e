from dataclasses import replace
from pathlib import Path

from .contracts import ObservationBookingNeed, decode
from .coast_notices.service import BoardwalkBulletinRegister
from .shore_names.service import parse_pier_query, review_index_dictionary
from .pier_postings.service import index_boardwalk_bulletin, retrieve_boardwalk_bulletins
from .bay_segments.service import screen_boardwalk_bulletins, visible_boardwalk_bulletins
from .observation_validity.service import context_for_boardwalk_bulletins
from .notice_ordering.service import order_pier_matches
from .harbor_notices.service import write_harbor_notices
from .sync_relay import SyncRelay

TITLE = '潮汐观景通告增量检索'
PACKAGE = 'tide_visits'
PIER_LOOKUP = '/api/bays/notices'
PIER_EXPOSURE_ENABLED = False


class BoardwalkBulletinDesk:
    def __init__(self, path):
        self.pier_registry = BoardwalkBulletinRegister(path, index_boardwalk_bulletin, retire_boardwalk_bulletin_withdrawals=False, validate=check_pier_publication)
        self.relay = SyncRelay(path)

    def health(self):
        pier_edition_id = self.pier_registry.current_pier()
        return {'service': PACKAGE, 'status': 'ready' if pier_edition_id else 'waiting-for-catalog', 'release': pier_edition_id}

    def seed(self, path):
        bundle = decode(Path(path).read_text(encoding='utf-8'))
        return self.pier_registry.publish(bundle['initial'])

    def search(self, pier_request_body, actor):
        observation_booking_need = ObservationBookingNeed.from_body(pier_request_body, actor)

        def evaluate_pier(pier_edition, traffic, prior_pier_receipt):
            pier_query = parse_pier_query(observation_booking_need, pier_edition.pier_rules)

            pier_visible, pier_exclusions = visible_boardwalk_bulletins(pier_edition, pier_query)
            pool = retrieve_boardwalk_bulletins(pier_query, pier_edition, pier_visible)
            pier_eligible_pool = screen_boardwalk_bulletins(pool.pier_matches, pier_query, pier_edition.pier_rules)
            if pier_exclusions:
                pier_eligible_pool = replace(pier_eligible_pool, pier_rejections=pier_eligible_pool.pier_rejections | pier_exclusions)
            contextual = context_for_boardwalk_bulletins(pier_eligible_pool.pier_eligible, pier_query, pier_edition, traffic)
            selected = order_pier_matches(contextual, pier_query, pier_edition.pier_rules)
            return write_harbor_notices(pier_edition, pier_query, pool, pier_eligible_pool, contextual, selected)

        return self.pier_registry.decide(observation_booking_need, pier_request_body, evaluate_pier)


def check_pier_publication(pier_rules):
    review_index_dictionary(pier_rules)
