from tests.fixtures_local import CatalogCase
from dataclasses import replace
from tide_visits.contracts import BoardwalkBulletinMatch, Rejected
from tide_visits.observation_validity.observations import index_feature, verify_pier_provenance, bind_index_observation


class TestOperationalSignals(CatalogCase):

    def run_feature(self, boardwalk_bulletin=None, pier_signals=None, **options):
        original = self.pier_record() if boardwalk_bulletin is None else boardwalk_bulletin
        return index_feature(BoardwalkBulletinMatch(original, 1.0, ('text',), pier_signals or {}), self.parse_pier_query(**options), self.pier_edition,
                       {'variant': original.get('variant', 'control'), 'reason': 'assigned'})

    def test_invalid_source_clock_is_excluded(self):
        # TRAP-42: An arrival or observation after the request cannot affect serving.
        pier_stamp = {'publisher': 'local-steward', 'recorded_at': self.pier_as_of+1, 'batch': 2}
        item = BoardwalkBulletinMatch(self.pier_record() | {'index_published_signal': pier_stamp}, 1.0)
        pier_record, pier_blocked = verify_pier_provenance(item, self.pier_edition, self.parse_pier_query())
        self.assertIsNone(pier_record)
        self.assertEqual(pier_blocked, 'signal-provenance-from-future')

    def test_future_business_reading_cannot_inflate_current_measurement(self):
        raw = self.pier_record() | {'plan_observation_updated_at': self.pier_as_of + 50}
        pier_selection = bind_index_observation(BoardwalkBulletinMatch(raw, 1.0), self.parse_pier_query(), self.pier_edition)
        self.assertIsNone(pier_selection.pier_signals['headroom_per_booking_group_cm'])

    def test_operational_observation_binds_row_and_rule_versions(self):
        measured = bind_index_observation(BoardwalkBulletinMatch(self.pier_record(), 1.0), self.parse_pier_query(), self.pier_edition)
        self.assertEqual(measured.pier_signals['boardwalk_bulletin_evidence'][0]['release'], 1)
        self.assertEqual(measured.pier_signals['boardwalk_bulletin_evidence'][0]['batch'], 'readings-1')
        self.assertIsNotNone(measured.pier_signals['headroom_per_booking_group_cm'])

    def test_optional_publisher_policy_fails_closed(self):
        policy = replace(self.pier_edition, pier_rules=self.pier_edition.pier_rules | {'require_provenance': True})
        _, pier_reason = verify_pier_provenance(BoardwalkBulletinMatch(self.pier_record(), 1.0), policy, self.parse_pier_query())
        self.assertEqual(pier_reason, 'signal-provenance-missing')

    def test_invalid_numeric_observation_is_rejected(self):
        malformed = self.pier_record() | {'boardwalk_clear_cm': 'broken units'}
        with self.assertRaises(Rejected):
            bind_index_observation(BoardwalkBulletinMatch(malformed, 1.0), self.parse_pier_query(), self.pier_edition)

    def test_expired_certificate_is_not_used(self):
        pier_result = self.run_feature(boardwalk_bulletin=self.pier_record() | {'certificate_until': self.pier_as_of})
        self.assertEqual(pier_result.code, 'expired-certificate')
