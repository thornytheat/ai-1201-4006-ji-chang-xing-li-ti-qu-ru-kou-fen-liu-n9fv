from copy import deepcopy
from tempfile import TemporaryDirectory
from pathlib import Path

from beltpilot.domain import ArrivalVisitor
from beltpilot.engine import ReclaimDesk, fixture_at, sample_actor
from tests.runtime_data import CaseData


def controlled_fixture():
    """Two domestic routes: a long current sign and a shorter alternative."""
    return {
        'actor': 'arrivals-terminal',
        'roles': ['dispatch'],
        'clock': 10000,
        'effective': 9000,
        'request': {'text': 'luggage', 'context': {'language': 'en', 'channel': 'display'}, 'limit': 4},
        'initial': {
            'records': [
                {
                    'id': 'route-long', 'label': 'Domestic luggage long corridor', 'group': 'fixed',
                    'text': 'Domestic luggage long corridor', 'tags': [], 'roles': [],
                    'begin': 9000, 'until': 20000, 'updated': 9000,
                    'meta': {'arm': 'stable', 'checkpoint': 'Hall A / belt 1',
                             'sign_code': 'A-01-LONG', 'walk_minutes': 8, 'languages': ['en', 'zh']},
                },
                {
                    'id': 'route-short', 'label': 'Domestic luggage short cut', 'group': 'fixed',
                    'text': 'Domestic luggage short cut', 'tags': [], 'roles': [],
                    'begin': 9000, 'until': 20000, 'updated': 9000,
                    'meta': {'arm': 'stable', 'checkpoint': 'Hall A / belt 2',
                             'sign_code': 'A-02-SHORT', 'walk_minutes': 3, 'languages': ['en', 'zh']},
                },
            ],
            'rules': [], 'signals': [], 'campaigns': [], 'exposures': [], 'config': {},
        },
        'expected': {'normal': 'assign-arrivals-sign', 'degraded': 'assign-arrivals-sign',
                     'first': 'route-long'},
    }


class TestContinuationSession(CaseData):
    def turn(self, number, at=None, **context):
        body = deepcopy(self.request)
        body['session'] = 'thread-9'
        body['turn'] = number
        if at is not None:
            body['at'] = at
        if context:
            body['context'] = {**body['context'], **context}
        return body

    def test_every_follow_up_returns_a_sign_or_manual_review(self):
        first = self.desk.decide(self.turn(1), self.actor)
        second = self.desk.decide(self.turn(2, walked_minutes=2), self.actor)
        for receipt in (first, second):
            self.assertIn(receipt['status'], ('assign-arrivals-sign', 'manual-review'))
        self.assertTrue(first['items'] or first['status'] == 'manual-review')
        self.assertIn('continuation', second)

    def test_continuation_keeps_sign_once_traveller_is_committed(self):
        first = self.desk.decide(self.turn(1), self.actor)
        prior_id = first['items'][0]['id']
        second = self.desk.decide(self.turn(2, walked_minutes=2), self.actor)
        self.assertEqual(second['items'][0]['id'], prior_id)
        self.assertEqual(second['continuation']['decision'], 'continue')
        self.assertEqual(second['continuation']['previous_sign'], prior_id)
        self.assertTrue(second['continuation']['explanation'])

    def test_retry_returns_original_receipt_and_keeps_continuation_position(self):
        first = self.desk.decide(self.turn(1), self.actor)
        retried = self.desk.decide(self.turn(1), self.actor)
        self.assertEqual(retried, first)
        second = self.desk.decide(self.turn(2), self.actor)
        self.assertEqual(second['continuation']['previous_sign'], first['items'][0]['id'])

    def test_skipped_question_restarts_judgement_without_continuation(self):
        first = self.desk.decide(self.turn(1), self.actor)  # noqa: F841
        # Turn 2 is never asked; turn 3 cannot inherit turn 1.
        third = self.desk.decide(self.turn(3), self.actor)
        self.assertEqual(third['continuation']['decision'], 'fresh')
        self.assertEqual(third['continuation']['previous_sign'], '')
        self.assertEqual(third['continuation']['reason_code'], 'no-prior-turn')

    def test_distinct_credentials_hold_distinct_continuation(self):
        first = self.desk.decide(self.turn(1), self.actor)
        other = ArrivalVisitor('second-person', self.actor.roles, True)
        foreign = self.desk.decide(self.turn(2), other)
        self.assertEqual(foreign['continuation']['decision'], 'fresh')

    def test_withdrawn_sign_stops_guiding_on_the_next_answer(self):
        first = self.desk.decide(self.turn(1), self.actor)
        prior_id = first['items'][0]['id']
        # The desk clock is pinned at demo['clock']; publish before that instant so
        # the new edition is the head frame at query time and the turn anchor matches.
        release_at = self.demo['clock'] - 100
        withdrawal = {
            'expected_cursor': 1,
            'effective': release_at,
            'patch': {'changes': [{'id': prior_id, 'action': 'withdraw', 'at': release_at}]},
        }
        self.desk.publish(withdrawal)
        follow = self.desk.decide(self.turn(2), self.actor)
        self.assertEqual(follow['cursor'], 2)
        self.assertNotEqual(follow['items'][0]['id'] if follow['items'] else prior_id, prior_id)
        self.assertEqual(follow['continuation']['reason_code'], 'prior-sign-withdrawn')

    def test_continuation_block_documents_switch_arithmetic(self):
        fixture = controlled_fixture()
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        desk = ReclaimDesk(Path(scratch.name) / 'route.sqlite', lambda: fixture['clock'])
        desk.seed(fixture)
        actor = sample_actor(fixture)
        first_body = deepcopy(fixture['request'])
        first_body['session'] = 'route-thread'
        first_body['turn'] = 1
        first = desk.decide(first_body, actor)
        self.assertEqual(first['items'][0]['id'], 'route-long')
        follow_body = deepcopy(fixture['request'])
        follow_body['session'] = 'route-thread'
        follow_body['turn'] = 2
        follow_body['context'] = {**follow_body['context'], 'walked_minutes': 0}
        follow = desk.decide(follow_body, actor)
        block = follow['continuation']
        self.assertEqual(block['decision'], 'switch')
        self.assertEqual(block['previous_sign'], 'route-long')
        self.assertEqual(block['walked_minutes'], 0)
        self.assertEqual(block['remaining_minutes'], 3)
        self.assertTrue(block['switched'])
        self.assertEqual(follow['items'][0]['id'], 'route-short')
        self.assertIn('saves', block['explanation'])

    def test_clock_progress_estimates_walked_distance(self):
        fixture = controlled_fixture()
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        desk = ReclaimDesk(Path(scratch.name) / 'route2.sqlite', lambda: fixture['clock'])
        desk.seed(fixture)
        actor = sample_actor(fixture)
        first_body = deepcopy(fixture['request'])
        first_body['session'] = 'route-thread-2'
        first_body['turn'] = 1
        first_body['at'] = 10000
        desk.decide(first_body, actor)
        # Three minutes later the traveller on the 8-minute route has 5 left; the
        # 3-minute alternative still wins, so the sign switches.
        follow_body = deepcopy(fixture['request'])
        follow_body['session'] = 'route-thread-2'
        follow_body['turn'] = 2
        follow_body['at'] = 10180
        follow = desk.decide(follow_body, actor)
        self.assertEqual(follow['continuation']['walked_minutes'], 3)
        self.assertEqual(follow['continuation']['decision'], 'switch')

    def test_manual_handoff_turn_does_not_chain_to_earlier_sign(self):
        first = self.desk.decide(self.turn(1, language='zh'), self.actor)
        self.assertEqual(first['status'], 'assign-arrivals-sign')
        handoff = self.desk.decide(self.turn(2, language='es'), self.actor)
        self.assertEqual(handoff['status'], 'manual-review')
        # The manual turn issued no sign, so turn 3 restarts judgement.
        next_question = self.desk.decide(self.turn(3, language='en'), self.actor)
        self.assertEqual(next_question['continuation']['decision'], 'fresh')
        self.assertEqual(next_question['continuation']['reason_code'], 'no-prior-turn')

    def test_marginally_shorter_new_route_does_not_force_backtrack(self):
        fixture = controlled_fixture()
        # Add a second alternative that is only one minute shorter from the entrance
        # than the long route but the traveller has already walked most of the long one.
        fixture['initial']['records'].append({
            'id': 'route-mid', 'label': 'Domestic luggage middle path', 'group': 'fixed',
            'text': 'Domestic luggage middle path', 'tags': [], 'roles': [],
            'begin': 9000, 'until': 20000, 'updated': 9000,
            'meta': {'arm': 'stable', 'checkpoint': 'Hall A / belt 3',
                     'sign_code': 'A-03-MID', 'walk_minutes': 7, 'languages': ['en', 'zh']},
        })
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        desk = ReclaimDesk(Path(scratch.name) / 'backtrack.sqlite', lambda: fixture['clock'])
        desk.seed(fixture)
        actor = sample_actor(fixture)
        first_body = deepcopy(fixture['request'])
        first_body['session'] = 'backtrack-thread'
        first_body['turn'] = 1
        first = desk.decide(first_body, actor)
        self.assertEqual(first['items'][0]['id'], 'route-long')
        # Walked 6 of the 8-minute route -> 2 remain; the 7-minute alternative and the
        # 3-minute shortcut both cost more remaining walking, so stay on route-long.
        follow_body = deepcopy(fixture['request'])
        follow_body['session'] = 'backtrack-thread'
        follow_body['turn'] = 2
        follow_body['context'] = {**follow_body['context'], 'walked_minutes': 6}
        follow = desk.decide(follow_body, actor)
        self.assertEqual(follow['items'][0]['id'], 'route-long')
        self.assertEqual(follow['continuation']['decision'], 'continue')
        self.assertFalse(follow['continuation']['switched'])
        self.assertEqual(follow['continuation']['remaining_minutes'], 2)
