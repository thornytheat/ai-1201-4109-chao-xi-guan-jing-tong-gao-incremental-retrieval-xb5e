from tests.fixtures_local import CatalogCase
from tide_visits.contracts import ObservationBookingNeed, Rejected
from tide_visits.shore_names.service import parse_pier_query, review_index_dictionary
from tide_visits.shore_names.formulation import lex


class TestQueryIntake(CatalogCase):

    def test_query_normalizes_to_search_terms(self):
        packet = self.parse_pier_query()
        self.assertIn('tidal', packet.pier_terms)
        self.assertEqual(packet.pier_area, 'north')

    def test_request_limits_reject_boolean_values(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_pier_query(limit=True)
        self.assertEqual(fault.exception.code, 'invalid-integer')

    def test_area_scope_is_validated(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_pier_query(options={'bay': 'outside-registry'})
        self.assertIn(fault.exception.code, ('unknown-area', 'conflicting-area'))

    def test_measurement_request_contract(self):
        packet = self.parse_pier_query(options={'observation_booking_need': {'boardwalk_clear_cm': 10}})
        self.assertEqual(packet.pier_constraints, {'boardwalk_clear_cm': 10.0})
        with self.assertRaises(Rejected):
            self.parse_pier_query(options={'observation_booking_need': {'unpublished_dimension': 10}})

    def test_offsets_point_back_to_original_input(self):
        # TRAP-45: Unicode normalization may change glyphs without moving the original span.
        raw = '🔥 Ｂirch cáfe ﬁttings'
        parsed = lex(raw)
        self.assertEqual(parsed[0].text, 'birch')
        self.assertEqual(raw[parsed[0].start:parsed[0].end], 'Ｂirch')
        self.assertEqual(parsed[-1].text, 'fittings')

    def test_numeric_identifier_cannot_be_normalized_away(self):
        with self.assertRaises(Rejected) as fault:
            review_index_dictionary(self.pier_edition.pier_rules | {'observation_booking_need_aliases': {'case 110': 'case'}})
        self.assertEqual(fault.exception.code, 'protected-model-code')

    def test_longest_rule_wins_without_recursive_expansion(self):
        policy = self.pier_edition.pier_rules | {'observation_booking_need_aliases': {'rotary': 'fitting', 'rotary lock': 'retainer', 'retainer': 'catch'}}
        raw = ObservationBookingNeed.from_body(self.pier_request_body(pier_query_value='rotary lock'), self.reader)
        plan = parse_pier_query(raw, policy)
        self.assertEqual(plan.pier_terms, ('retainer',))
        self.assertEqual(plan.pier_changes[0]['before'], 'rotary lock')
