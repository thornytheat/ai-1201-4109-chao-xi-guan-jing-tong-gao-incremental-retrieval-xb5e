from tempfile import TemporaryDirectory
import json
from pathlib import Path
from unittest import TestCase

from tide_visits.contracts import BoardwalkBulletinReader, ObservationBookingNeed
from tide_visits.portal import BoardwalkBulletinDesk
from tide_visits.shore_names.service import parse_pier_query

SAMPLE = Path(__file__).resolve().parents[1] / 'sample_data' / 'field_catalog.json'


class CatalogCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'catalog.state'
        self.portal = BoardwalkBulletinDesk(self.path)
        self.sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        self.request = self.sample['request']
        self.pier_as_of = self.request['at']
        self.reader = BoardwalkBulletinReader('default-reader', ('public',))
        self.portal.seed(SAMPLE)
        self.pier_edition = self.portal.pier_registry.pier_snapshot()
        self.first = self.sample['initial']['upsert'][0]

    def pier_request_body(self, **pier_changes):
        original = dict(self.request)
        for external, internal in (('query', 'pier_query_value'), ('at', 'pier_as_of'), ('revision', 'pier_edition_id')):
            if internal in pier_changes:
                pier_changes[external] = pier_changes.pop(internal)
        if 'options' in pier_changes:
            pier_changes['options'] = original['options'] | pier_changes['options']
        return original | pier_changes

    def parse_pier_query(self, **pier_changes):
        return parse_pier_query(ObservationBookingNeed.from_body(self.pier_request_body(**pier_changes), self.reader), self.pier_edition.pier_rules)

    def perform(self, **pier_changes):
        return self.portal.search(self.pier_request_body(**pier_changes), self.reader)

    def amend_pier(self, pier_edition_id=1, **pier_changes):
        if 'pier_rules' in pier_changes:
            pier_changes['settings'] = pier_changes.pop('pier_rules')
        return self.portal.pier_registry.publish({'base': pier_edition_id, 'operation_id': f'change-{pier_edition_id}'} | pier_changes)

    def pier_record(self, pier_position=0):
        key = self.sample['initial']['upsert'][pier_position]['id']
        return next(boardwalk_bulletin for boardwalk_bulletin in self.pier_edition.boardwalk_bulletin_records if boardwalk_bulletin['id'] == key)
