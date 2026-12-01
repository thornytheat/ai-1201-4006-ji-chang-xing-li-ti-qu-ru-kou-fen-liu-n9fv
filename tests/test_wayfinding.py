import json

from beltpilot.wayfinding.contracts import Continuation, walked_minutes
from beltpilot.wayfinding.service import adjudicate, encode_anchor, parse_anchor
from tests.runtime_data import CaseData


class TestAnchor(CaseData):
    def test_round_trip_preserves_previous_sign(self):
        anchor = encode_anchor('belt-beta', 3, 12000)
        decoded = parse_anchor(anchor)
        self.assertEqual(decoded, Continuation(sign_id='belt-beta', route_minutes=3, issued_at=12000))

    def test_blank_and_foreign_anchor_starts_fresh(self):
        self.assertEqual(parse_anchor(''), Continuation())
        self.assertEqual(parse_anchor('not-json'), Continuation())
        broken = json.dumps({'sign_id': 'belt-beta'})  # missing required fields
        self.assertEqual(parse_anchor(broken), Continuation())

    def test_walked_minutes_never_exceeds_route(self):
        prior = Continuation(sign_id='belt-beta', route_minutes=4, issued_at=10000)
        self.assertEqual(walked_minutes(prior, 10240), 4)
        self.assertEqual(walked_minutes(prior, 10120), 2)


class TestAdjudication(CaseData):
    def decide_offers(self, **context):
        request = dict(self.request)
        request['context'] = {**self.request['context'], **context}
        from beltpilot.arrival_identity.service import prepare
        from beltpilot.traffic_breaker.service import rank
        query = prepare(request, self.actor, self.frame, self.query.at)
        ranked = rank(query, self.offers, self.source, self.frame)
        return query, self.offers, ranked

    def test_first_turn_issues_fresh_sign_without_continuation(self):
        query, offers, ranked = self.decide_offers()
        verdict = adjudicate(query, offers, Continuation(), self.frame)
        self.assertEqual(verdict.decision, 'fresh')
        self.assertEqual(verdict.chosen.record.key, offers[0].record.key)
        self.assertEqual(ranked.routed_signs[0].record.key, self.demo['expected']['first'])
        self.assertEqual(verdict.previous, '')
        self.assertEqual(verdict.reason_code, 'no-prior-turn')
        self.assertFalse(verdict.switched)

    def test_keeps_sign_while_walked_path_keeps_total_shorter(self):
        # Prior sign belt-base is a 4 minute route; traveller has walked 3 of them.
        prior = Continuation(sign_id='belt-base', route_minutes=4, issued_at=self.query.at - 180)
        query, offers, _ranked = self.decide_offers()
        verdict = adjudicate(query, offers, prior, self.frame)
        self.assertEqual(verdict.chosen.record.key, 'belt-base')
        self.assertEqual(verdict.decision, 'continue')
        self.assertFalse(verdict.switched)
        self.assertEqual(verdict.walked_minutes, 3)
        self.assertIn('remaining', verdict.explanation)

    def test_switches_when_new_route_saves_walking_net_of_backtrack(self):
        # Traveller barely started a long 8 minute route; a 3 minute route is closer overall.
        prior = Continuation(sign_id='belt-intl', route_minutes=8, issued_at=self.query.at - 30)
        query, offers, _ranked = self.decide_offers()
        verdict = adjudicate(query, offers, prior, self.frame)
        self.assertEqual(verdict.decision, 'switch')
        self.assertTrue(verdict.switched)
        self.assertNotEqual(verdict.chosen.record.key, 'belt-intl')
        self.assertEqual(verdict.reason_code, 'switch-saves-walk')
        self.assertIn('walked', verdict.explanation)

    def test_tie_keeps_the_traveller_on_the_current_sign(self):
        # Remaining on the old route equals the full new route: do not force a backtrack.
        prior = Continuation(sign_id='belt-base', route_minutes=4, issued_at=self.query.at - 60)
        query, offers, _ranked = self.decide_offers(walked_minutes=1)
        verdict = adjudicate(query, offers, prior, self.frame)
        self.assertEqual(verdict.chosen.record.key, 'belt-base')
        self.assertEqual(verdict.decision, 'continue')
        self.assertEqual(verdict.reason_code, 'tie-keep-current')

    def test_withdrawn_prior_sign_is_reassigned_immediately(self):
        # The prior sign is no longer among the eligible offers after a rule update.
        prior = Continuation(sign_id='belt-base', route_minutes=4, issued_at=self.query.at - 60)
        query, offers, _ranked = self.decide_offers()
        surviving = tuple(offer for offer in offers if offer.record.key != 'belt-base')
        verdict = adjudicate(query, surviving, prior, self.frame)
        self.assertEqual(verdict.decision, 'switch')
        self.assertEqual(verdict.reason_code, 'prior-sign-withdrawn')
        self.assertNotEqual(verdict.chosen.record.key, 'belt-base')

    def test_withdrawn_prior_sign_with_no_replacement_goes_manual(self):
        prior = Continuation(sign_id='belt-base', route_minutes=4, issued_at=self.query.at - 60)
        query, _offers, _ranked = self.decide_offers()
        verdict = adjudicate(query, (), prior, self.frame)
        self.assertEqual(verdict.decision, 'manual')
        self.assertEqual(verdict.reason_code, 'prior-sign-withdrawn')
        self.assertIsNone(verdict.chosen)
        self.assertEqual(verdict.previous, 'belt-base')

    def test_explicit_progress_overrides_clock_estimate(self):
        prior = Continuation(sign_id='belt-base', route_minutes=4, issued_at=self.query.at - 180)
        query, offers, _ranked = self.decide_offers(walked_minutes=0)
        verdict = adjudicate(query, offers, prior, self.frame)
        # No progress yet, so the shorter treatment route wins on total walking time.
        self.assertEqual(verdict.decision, 'switch')
        self.assertEqual(verdict.walked_minutes, 0)
