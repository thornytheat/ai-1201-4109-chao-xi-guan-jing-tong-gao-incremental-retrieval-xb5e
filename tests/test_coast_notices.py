from tests.fixtures_local import CatalogCase
from tide_visits.contracts import Rejected
from tide_visits.portal import BoardwalkBulletinDesk


class TestReleaseLedger(CatalogCase):

    def test_publications_advance_and_retry_is_idempotent(self):
        options = {'settings': {'review_note': 'verified by steward'}}
        once = self.amend_pier(**options)
        repeated = self.amend_pier(**options)
        self.assertEqual(once, repeated)
        self.assertEqual(self.portal.pier_registry.current_pier(), 2)

    def test_operation_key_cannot_describe_two_amendments(self):
        self.amend_pier(pier_rules={'review_note': 'first'})
        with self.assertRaisesRegex(Rejected, r'[Oo]peration|identifier|token'):
            self.amend_pier(pier_rules={'review_note': 'changed'})

    def test_release_restores_previous_postings(self):
        # TRAP-54: A historical edition must pair records with its own index.
        key = self.first['id']
        cue = 'backdated-phrase'
        self.amend_pier(upsert=[self.first | {'boardwalk_bulletin_terms': [cue]}])
        self.assertIn(key, self.portal.pier_registry.pier_snapshot().postings[cue])
        self.assertNotIn(cue, self.portal.pier_registry.pier_snapshot(1).postings)
        restore = self.portal.pier_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-postings'})
        self.assertEqual(restore['revision'], 3)
        self.assertNotIn(cue, self.portal.pier_registry.pier_snapshot().postings)

    def test_permanent_withdrawal_survives_rollback(self):
        key = self.first['id']
        self.amend_pier(ban=[key])
        self.portal.pier_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-others'})
        self.assertNotIn(key, {boardwalk_bulletin['id'] for boardwalk_bulletin in self.portal.pier_registry.pier_snapshot().boardwalk_bulletin_records})
        self.assertNotIn(key, {boardwalk_bulletin['id'] for boardwalk_bulletin in self.portal.pier_registry.pier_snapshot(1).boardwalk_bulletin_records})

    def test_two_writers_cannot_both_advance_same_base(self):
        from concurrent.futures import ThreadPoolExecutor

        def write(name):
            try:
                return self.amend_pier(operation_id=name, pier_rules={'revision_writer': name})['revision']
            except Rejected as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            pier_observed = set(pool.map(write, ('publisher-a', 'publisher-b')))
        self.assertEqual(pier_observed, {2, 'stale-base'})

    def test_new_process_recovers_same_release_data(self):
        self.amend_pier(pier_rules={'verified': True})
        pier_window = BoardwalkBulletinDesk(self.path).pier_registry.pier_snapshot()
        self.assertEqual(pier_window.pier_edition_id, 2)
        self.assertIs(pier_window.pier_rules['verified'], True)

    def test_bad_amendment_rolls_back_atomically(self):
        item = self.first | {'boardwalk_bulletin_terms': ['removed marker']}
        with self.assertRaises(Rejected):
            self.amend_pier(upsert=[item], pier_rules={'observation_booking_need_aliases': {'part 420': 'no-model'}})
        self.assertEqual(self.portal.pier_registry.current_pier(), 1)
        self.assertNotIn('removed', self.portal.pier_registry.pier_snapshot().postings)
