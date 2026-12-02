from tests.fixtures_local import CatalogCase
from tide_visits.bay_segments.conditions import check_pier_eligibility


class TestEligibility(CatalogCase):

    def evaluate_pier(self, pier_record=None, **pier_changes):
        return check_pier_eligibility(self.pier_record() if pier_record is None else pier_record, self.parse_pier_query(**pier_changes), self.pier_edition.pier_rules)

    def test_effective_window_uses_exclusive_end(self):
        end = self.pier_record()['boardwalk_bulletin_live_until']
        self.assertEqual(self.evaluate_pier(pier_as_of=end).code, 'outside-effective-window')

    def test_missing_operational_state_never_defaults_open(self):
        broken = dict(self.pier_record())
        del broken['notice_state']
        self.assertEqual(self.evaluate_pier(broken).code, 'malformed-state')

    def test_malformed_dates_are_masked_independently(self):
        # TRAP-44: The broken record cannot poison or pass the eligible set.
        pier_match = self.pier_record() | {'boardwalk_bulletin_live_from': 'late'}
        self.assertEqual(self.evaluate_pier(pier_match).code, 'malformed-integer')
        self.assertTrue(self.evaluate_pier().usable)

    def test_unexpected_area_does_not_pass(self):
        notice = self.pier_record() | {'area': 'unserved'}
        self.assertEqual(self.evaluate_pier(notice).code, 'out-of-area')

    def test_operator_hold_expires_at_upper_boundary(self):
        pier_active = {'code': 'close-for-review', 'from': self.pier_as_of-1, 'until': self.pier_as_of+50}
        item = self.pier_record() | {'boardwalk_bulletin_holds': [pier_active]}
        self.assertEqual(self.evaluate_pier(item).code, 'operator-hold')
        self.assertTrue(self.evaluate_pier(item, pier_as_of=self.pier_as_of+50).usable)

    def test_missing_required_clearance_is_visible_as_a_hold(self):
        pier_query_value = self.parse_pier_query()
        rule = self.pier_edition.pier_rules | {'clearance_version': 8}
        self.assertEqual(check_pier_eligibility(self.pier_record(), pier_query_value, rule).code, 'clearance-version-unavailable')

    def test_domain_operational_rule(self):
        self.assertEqual(self.evaluate_pier(self.pier_record() | {'bulletin_sequence': 1}).code, 'superseded-notice')
