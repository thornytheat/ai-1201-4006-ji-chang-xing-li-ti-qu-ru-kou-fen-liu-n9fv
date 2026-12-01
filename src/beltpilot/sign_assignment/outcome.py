from dataclasses import dataclass
from ..domain import InputError, string_set, wording
from .contracts import Instruction, identifier, integral, percentage


@dataclass(frozen=True)
class Direction:
    checkpoint: str
    screen: str
    minutes: int
    languages: frozenset[str]

    @classmethod
    def from_sign(cls, record):
        target = identifier(record, 'checkpoint')
        screen = identifier(record, 'sign_code')
        walk = integral(record, 'walk_minutes', 0, largest=120)
        languages = string_set(record.indicator_data.get('languages', []), 'display languages')
        if not screen or not target:
            raise InputError('unregistered sign')
        return cls(target, screen, walk, languages)


def issue(query, selection):
    arm = selection.experiment_summary.get('arm','stable')
    campaign = selection.experiment_summary.get('campaign','')
    cause = selection.experiment_summary.get('cause',selection.cause)
    preferred = wording(query.sign_requirements.get('language', ''), 'traveller display language',24)
    if not selection.routed_signs:
        return Instruction.manual('refer-to-arrivals-desk', selected_arm=arm, assignment_reason=cause)
    hit = selection.routed_signs[0]
    try:
        sign = Direction.from_sign(hit.record)
    except InputError:
        return Instruction.manual('contact-terminal-coordinator', arm=arm)
    if preferred and preferred not in sign.languages:
        return Instruction.manual('route-to-multilingual-desk', arm=arm, requested_language=preferred)
    item = {'id':hit.record.key, 'sign_code':sign.screen, 'destination':sign.checkpoint,
            'walk_minutes':sign.minutes, 'arm':arm,'campaign':campaign}
    return Instruction('assign-arrivals-sign', (item,), ('log-actual-display-before-attribution',),
                       details={'assignment_reason':cause,'assignment_fraction':percentage(selection.experiment_summary.get('bucket',0),10000)})


def checks_for(instruction):
    if not instruction.items:
        return {'display_required':False,'manual_handoff':True,'attribution':None}
    assigned = instruction.items[0]
    attribution = None
    if assigned['campaign']:
        attribution = {'campaign':assigned['campaign'],'arm':assigned['arm'], 'screen':assigned['sign_code']}
    extra = instruction.details.get('assignment_reason')
    breaker = extra if isinstance(extra,str) and ('breaker' in extra or extra.startswith('invalid-')) else None
    return {'display_required':True,'manual_handoff':False,'attribution':attribution,
            'breaker':breaker,'arrival_location':assigned['destination']}




def ops_check(brief, items):
    language = brief.get('language','')
    if not items:
        return {'required_language':language,'viewport':None,'needs_agent':True}
    destination = items[0]
    return {'required_language':language,'viewport':destination['sign_code'],'needs_agent':False,
            'walk_seconds':destination['walk_minutes']*60, 'display_receipt_pending':bool(destination['campaign']),
            'routing_message':f"{destination['destination']} | {destination['sign_code']}"}
