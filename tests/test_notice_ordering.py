from tests.fixtures_local import CatalogCase
from tide_visits.contracts import BoardwalkBulletinMatch
from tide_visits.pier_postings.service import retrieve_boardwalk_bulletins
from tide_visits.bay_segments.service import screen_boardwalk_bulletins, visible_boardwalk_bulletins
from tide_visits.observation_validity.service import context_for_boardwalk_bulletins
from tide_visits.notice_ordering.service import order_pier_matches
from tide_visits.observation_validity.contracts import BoardwalkBulletinContext


class TestLiveSelection(CatalogCase):

    def ordered(self, **pier_changes):
        instructions = self.parse_pier_query(**pier_changes)
        pier_visible = visible_boardwalk_bulletins(self.pier_edition, instructions)[0]
        pier_matches = retrieve_boardwalk_bulletins(instructions, self.pier_edition, pier_visible)
        pier_eligible = screen_boardwalk_bulletins(pier_matches.pier_matches, instructions, self.pier_edition.pier_rules)
        quoted = context_for_boardwalk_bulletins(pier_eligible.pier_eligible, instructions, self.pier_edition, None)
        return order_pier_matches(quoted, instructions, self.pier_edition.pier_rules)

    def test_default_order_is_nonempty_and_unique(self):
        selected = self.ordered()
        self.assertTrue(selected.found)
        self.assertEqual(len(selected.found), len({pier_match.key for pier_match in selected.found}))

    def test_irrelevant_numeric_outlier_does_not_propagate(self):
        # TRAP-32: Invalid floating-point scores cannot enter ordering or JSON.
        pier_matches = BoardwalkBulletinContext((BoardwalkBulletinMatch(self.pier_record(), float('nan')),), {})
        pier_outcome = order_pier_matches(pier_matches, self.parse_pier_query(), self.pier_edition.pier_rules)
        self.assertFalse(pier_outcome.found)
        self.assertEqual(pier_outcome.holds['invalid-relevance'], 1)

    def test_empty_candidates_preserve_route_metadata(self):
        state = BoardwalkBulletinContext((), {}, {'variant': 'control'})
        pier_result = order_pier_matches(state, self.parse_pier_query(), self.pier_edition.pier_rules)
        self.assertEqual(pier_result.route, {'variant': 'control'})
        self.assertFalse(pier_result.found)

    def test_request_floor_can_disqualify_results(self):
        state = self.ordered(options={'minimum_relevance': 100_000})
        self.assertFalse(state.found)
        self.assertIn('insufficient-relevance', state.holds)

    def test_output_order_is_stable_across_identical_requests(self):
        original = self.ordered()
        another = self.ordered()
        self.assertEqual([pier_match.key for pier_match in original.found], [pier_match.key for pier_match in another.found])

    def test_selected_items_are_traceable_to_scored_candidates(self):
        selected = self.ordered()
        for pier_result in selected.found:
            self.assertIsInstance(pier_result.pier_signals['index_priority_score'], float)
            self.assertGreater(pier_result.boardwalk_bulletin['_revision'], 0)

    def test_preference_changes_actual_business_selection(self):
        pier_chosen = self.ordered()
        self.assertIn('older-notice-in-series', pier_chosen.holds)
        self.assertEqual(len(pier_chosen.found), len({item.boardwalk_bulletin['boardwalk_bulletin_group'] for item in pier_chosen.found}))
