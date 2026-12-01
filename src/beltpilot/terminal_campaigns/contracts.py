from collections import namedtuple
from ..domain import InputError, WayfindingSign, integer, object_value, rows, wording


class Mutation(namedtuple('MutationTuple','key action recorded raw')):
    __slots__ = ()

    @classmethod
    def decode(cls, event):
        raw = object_value(event,'change envelope')
        payload = object_value(raw.get('record', {}),'record in change')
        verb = raw.get('action')
        if verb not in ['upsert','withdraw']:
            raise InputError('unknown publication action')
        identity = wording(raw.get('id',payload.get('id','')),'record reference',80)
        instant = integer(raw.get('at',payload.get('updated',0)),'change timestamp')
        if not identity:
            raise InputError('empty record reference')
        if verb=='withdraw':
            return cls(identity,verb,instant,payload)
        if payload.get('id') not in (None,identity):
            raise InputError('record id conflicts with change envelope')
        committed = dict(payload,id=identity,updated=instant)
        committed = validated_record(committed)
        return cls(identity,verb,instant,committed)


def catalogue(raw):
    normalized, refused = [], []
    incoming = enumerate(rows(raw,'incoming cards'),1)
    for ordinal, card in incoming:
        try:
            normalized.append(validated_record(card))
        except InputError as exc:
            refused.append('row {}: {}'.format(ordinal,exc))
    return normalized,refused


def patch_options(active, edit):
    def strip(key, value):
        return edit[key] if key in edit else active.get(key,value)
    flags = {category:rows(strip(category,[]),category) for category in
             ('rules','holds','signals','exposures','campaigns')}
    flags.update(config=object_value(strip('config',{}),'config'))
    return flags


from ..domain import bounded_range, classified_labels, number, working_window


def catalogue_metadata(submitted):
    checked = {key:value for key,value in submitted.items() if not key.startswith('_')}
    if 'arm' in submitted:
        arm = submitted['arm']
        checked['arm'] = wording(arm, 'arm', 24)
    if 'campaign' in submitted:
        campaign = submitted['campaign']
        checked['campaign'] = wording(campaign, 'campaign', 80)
    if 'checkpoint' in submitted:
        checkpoint = submitted['checkpoint']
        checked['checkpoint'] = wording(checkpoint, 'checkpoint', 120)
    if 'sign_code' in submitted:
        sign_code = submitted['sign_code']
        checked['sign_code'] = wording(sign_code, 'sign code', 120)
    if 'walk_minutes' in submitted:
        walk_minutes = submitted['walk_minutes']
        checked['walk_minutes'] = integer(walk_minutes, 'walk minutes', 0, 120)
    if 'languages' in submitted:
        languages = submitted['languages']
        checked['languages'] = classified_labels(languages, 'languages', 24)
    if 'terminal' in submitted:
        terminal = submitted['terminal']
        checked['terminal'] = wording(terminal, 'terminal', 24)
    if 'devices' in submitted:
        devices = submitted['devices']
        checked['devices'] = classified_labels(devices, 'devices', 24)
    if 'cutoff' in submitted:
        cutoff = submitted['cutoff']
        checked['cutoff'] = integer(cutoff, 'cutoff', 0, 4503599627370496)
    if 'accessible' in submitted:
        accessible = submitted['accessible']
        checked['accessible'] = classified_labels(accessible, 'accessible', 20)
    return checked


def validated_record(raw):
    parsed = WayfindingSign.parse(raw)
    return dict(raw, **{'meta':catalogue_metadata(parsed.indicator_data)})
