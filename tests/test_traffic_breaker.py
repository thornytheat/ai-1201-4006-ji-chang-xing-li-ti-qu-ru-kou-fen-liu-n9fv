from dataclasses import replace
from math import isfinite
from beltpilot.domain import InputError
from beltpilot.traffic_breaker.service import explain_order, rank, score_intervals, select_position
from tests.runtime_data import CaseData


class TestOrder(CaseData):
    def test_empty_selection_has_reason_and_metrics(self):
        result = rank(self.query,(),self.source,self.frame)
        self.assertEqual(result.cause,'no-eligible-retrieval')
        self.assertIsNone(score_intervals(result)['gap'])

    def test_rank_floor_never_invents_candidates(self):
        blocked = self.with_state(config={'ranking':{'minimum_score':999}})
        result = rank(self.query,self.offers,self.source,blocked)
        self.assertEqual(result.routed_signs,())
        self.assertEqual(result.cause,'below-retrieval-floor')
        self.assertEqual(result.experiment_summary['evaluated'],len(self.offers))

    def test_position_lookup_uses_selected_keys(self):
        stable = self.choice.routed_signs[0].record.key
        self.assertEqual(select_position(self.choice,stable),1)
        self.assertIsNone(select_position(self.choice,'missing'))

    def test_single_query_has_bounded_result(self):
        trial = rank(replace(self.query,limit=1),self.offers,self.source,self.frame)
        self.assertEqual(len(trial.routed_signs),1)
        self.assertTrue(isfinite(trial.routed_signs[0].score))

    def test_inspection_reconciles_recall_against_rank(self):
        experiment_summary = explain_order(self.offers,self.choice,1)
        self.assertEqual(experiment_summary['selected'],len(self.choice.routed_signs))
        self.assertEqual(experiment_summary['results'][0]['position'],1)
        self.assertGreater(experiment_summary['recall_to_selection'],0)
        possible = {item.record.key for item in self.offers}
        self.assertTrue(all(item.record.key in possible for item in self.choice.routed_signs))

    def test_invalid_policy_values_fail_clearly(self):
        bad = self.with_state(config={'ranking':{'group_cap':-2}})
        with self.assertRaisesRegex(InputError,'maximum per group'):
            rank(self.query,self.offers,self.source,bad)


from beltpilot.traffic_breaker.ordering import active_campaigns, check_breaker, slot


class TestTrafficGuard(CaseData):
    def test_single_campaign_per_layer(self):
        active = active_campaigns(self.source.exposure_data['campaigns'],self.query)
        self.assertEqual([campaign['id'] for campaign in active],['floor-path'])
        self.assertEqual(slot('a','bc'),slot('a','bc'))
        self.assertNotEqual(slot('a','bc'),slot('ab','c'))

    def test_excess_errors_revert_to_stable(self):
        release = self.desk.publish(self.demo['incident'])
        decision = self.desk.decide(self.request,self.actor)
        self.assertEqual(decision['cursor'],release['cursor'])
        self.assertEqual(decision['items'][0]['arm'],'stable')
        self.assertEqual(decision['details']['assignment_reason'],'fault-rate-breaker')

    def test_sample_ratio_guard_uses_expected_counts(self):
        profile = {'treatment_bp':5000,'minimum_events':10,'max_errors':1}
        self.assertEqual(check_breaker(profile,{'stable':50,'treatment':50},0),'')
        self.assertEqual(check_breaker(profile,{'stable':90,'treatment':10},0),'sample-ratio-breaker')
