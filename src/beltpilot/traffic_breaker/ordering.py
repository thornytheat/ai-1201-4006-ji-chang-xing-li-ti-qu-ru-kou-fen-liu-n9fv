from hashlib import blake2b
from math import fsum
from ..domain import InputError, integer, number, object_value, string_set, wording
from .contracts import Selection


def slot(*parts):
    framed = ''.join(f'{len(part)}:{part}' for part in parts)
    binary = blake2b(framed.encode(), digest_size=8).digest()
    return int.from_bytes(binary, 'big') * 10000 // 2**64


def active_campaigns(settings, query):
    by_group = {}
    for raw in settings:
        try:
            row = object_value(raw, 'experiment configuration')
            key = wording(row['id'], 'campaign id', 80)
            layer = wording(row['layer'], 'mutex layer', 80)
            first = integer(row['begin'], 'campaign begin')
            last = integer(row['until'], 'campaign until')
            focused = string_set(row.get('segments', []), 'target segments')
            precedence = integer(row.get('priority', 0), 'campaign priority', 0, 100)
        except (KeyError, InputError):
            continue
        if first <= query.at < last and focused <= set(query.sign_requirements['segments']):
            choice = (precedence, key, row)
            if layer not in by_group or choice[:2] > by_group[layer][:2]:
                by_group[layer] = choice
    return [choice[2] for _, choice in sorted(by_group.items())]


def check_breaker(row, counts, failures):
    window = integer(row.get('minimum_events', 8), 'trigger count', 1, 10000)
    if sum(counts.values()) < window:
        return ''
    total = sum(counts.values())
    error_ceiling = number(row.get('max_errors', .25), 'error ceiling', 0, 1)
    if failures / total > error_ceiling:
        return 'fault-rate-breaker'
    weight = integer(row['treatment_bp'], 'treatment allocation', 1, 9999) / 10000
    if set(counts) - {'stable','treatment'}:
        return 'unknown-exposure-arm'
    expected = (total*weight,total*(1-weight))
    if min(expected) >= 5:
        delta = ((counts.get('treatment',0)-expected[0])**2/expected[0],
                 (counts.get('stable',0)-expected[1])**2/expected[1])
        threshold = number(row.get('imbalance_limit', 10.828), 'imbalance threshold', .1, 100)
        if fsum(delta) > threshold:
            return 'sample-ratio-breaker'
    return ''


def choose(query, offers, source, tune, config):
    baseline = next((item for item in offers if item.record.indicator_data.get('arm') == 'stable'), None)
    choices = active_campaigns(source.exposure_data.get('campaigns', []), query)
    if not choices:
        return Selection((baseline,) if baseline else (), {'arm':'stable','cause':'no-campaign'})
    policy = choices[0]
    key = policy['id']
    exposures = source.exposure_data.get('exposures', {}).get(key, {})
    failures = source.exposure_data.get('failures', {}).get(key, 0)
    try:
        breaker = check_breaker(policy, exposures, failures)
        ramp = integer(policy.get('ramp_bp', 10000), 'ramp', 0, 10000)
        weight = integer(policy.get('treatment_bp'), 'treatment allocation', 1, 9999)
    except InputError:
        breaker, ramp, weight = 'invalid-campaign-weights', 0, 5000
    arm = 'stable'
    selected = baseline
    assignment = slot(policy['layer'], key, query.actor.key)
    if not breaker and slot(policy['layer'], 'enrollment', query.actor.key) < ramp and assignment < weight:
        treatment = next((item for item in offers if item.record.indicator_data.get('arm') == 'treatment' and
                          item.record.indicator_data.get('campaign') == key), None)
        if treatment:
            selected, arm = treatment, 'treatment'
        else:
            breaker = 'missing-experiment-sign'
    signals = {'campaign':key, 'arm':arm,'bucket':assignment, 'cause':breaker or 'assigned', 'exposed':sum(exposures.values())}
    return Selection((selected,) if selected else (), signals, '' if selected else 'no-stable-sign')


def decision_metrics(query, selected, tuning):
    policy = selected.experiment_summary
    return {'effective_campaign':policy.get('campaign',''), 'served_arm':policy.get('arm','stable'),
            'attribution_pending':bool(selected.routed_signs),'health_observations':policy.get('exposed',0),
            'reason':policy.get('cause',selected.cause)}




def final_policy(query, chosen):
    from dataclasses import replace

    language = query.sign_requirements.get('language','')
    max_walk = query.sign_requirements.get('max_walk_minutes',120)
    if not chosen.routed_signs:
        return replace(chosen,experiment_summary=chosen.experiment_summary | {'display_validated':False})
    primary = chosen.routed_signs[0]
    face = primary.record.indicator_data
    instructions = face.get('languages',[])
    minutes = face.get('walk_minutes',0)
    display = {'requested_language':language,'usable_language':not language or language in instructions,
               'walk_budget_seconds':max_walk*60,'walk_margin_seconds':(max_walk-minutes)*60,
               'terminal_code':face.get('terminal',''),'code_for_attribution':face.get('sign_code','')}
    selected = replace(primary,assignment_basis=primary.assignment_basis | {'display_validation':display})
    return replace(chosen,routed_signs=(selected,),experiment_summary=chosen.experiment_summary | {'display_validated':display['usable_language'],
                    'repeat_attribution_key':[chosen.experiment_summary.get('campaign',''),primary.record.key]})
