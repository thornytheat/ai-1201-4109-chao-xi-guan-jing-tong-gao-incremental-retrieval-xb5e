from tests.fixtures_local import CatalogCase
from dataclasses import replace
from tide_visits.contracts import Rejected
from tide_visits.pier_postings.service import index_boardwalk_bulletin, retrieve_boardwalk_bulletins
from tide_visits.bay_segments.service import visible_boardwalk_bulletins


class TestRetrieval(CatalogCase):

    def gathered(self, **pier_changes):
        plan = self.parse_pier_query(**pier_changes)
        return retrieve_boardwalk_bulletins(plan, self.pier_edition, visible_boardwalk_bulletins(self.pier_edition, plan)[0]).pier_matches

    def test_query_returns_candidates_with_recall_channels(self):
        pier_matches = self.gathered()
        self.assertTrue(pier_matches)
        self.assertTrue(all(pier_option.pier_channels for pier_option in pier_matches))

    def test_permuting_visible_records_keeps_same_order(self):
        # TRAP-53: Result order must be invariant to source batch order.
        plan = self.parse_pier_query()
        pier_visible = visible_boardwalk_bulletins(self.pier_edition, plan)[0]
        normal = retrieve_boardwalk_bulletins(plan, self.pier_edition, pier_visible)
        permuted = retrieve_boardwalk_bulletins(plan, self.pier_edition, pier_visible[::-1])
        self.assertEqual([(pier_match.key, pier_match.pier_score) for pier_match in normal.pier_matches], [(pier_match.key, pier_match.pier_score) for pier_match in permuted.pier_matches])

    def test_index_drops_invalid_index_fields_but_keeps_other_terms(self):
        source = self.first | {'boardwalk_bulletin_terms': ['Abert', None, 13], 'text': 'Abert'}
        self.assertEqual(index_boardwalk_bulletin(source)['abert'], 2)

    def test_out_of_catalog_supply_source_is_rejected(self):
        with self.assertRaises(Rejected) as fault:
            self.gathered(options={'bay_sector_filter': ['not-on-register']})
        self.assertEqual(fault.exception.code, 'unregistered-pier-origin')

    def test_invalid_recall_capacity_cannot_silently_hide_candidates(self):
        instructions = self.parse_pier_query()
        invalid = replace(self.pier_edition, pier_rules=self.pier_edition.pier_rules | {'recall_limit': 0})
        with self.assertRaises(Rejected):
            retrieve_boardwalk_bulletins(instructions, invalid, visible_boardwalk_bulletins(self.pier_edition, instructions)[0])

    def test_query_with_no_hits_has_no_arbitrary_fallback_candidate(self):
        self.assertFalse(self.gathered(pier_query_value='cobaltbramble'))

    def test_prefix_search_exposes_prefix_channel(self):
        text = 'tidal boardwal'
        pier_matches_in_scope = self.gathered(pier_query_value=text, options={'prefix': True})
        self.assertTrue(any('prefix' in match.pier_channels for match in pier_matches_in_scope))
