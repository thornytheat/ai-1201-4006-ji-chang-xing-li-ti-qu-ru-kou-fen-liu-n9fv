from collections import Counter, defaultdict
from ..domain import InputError, fresh, integer, object_value, read_records, rows, wording
from .contracts import Mutation, catalogue


def merge_state(current, patch):
    snapshots, notices = catalogue(patch.get('records', current.get('records', [])))
    index = {snapshot['id']:snapshot for snapshot in snapshots}
    for raw in rows(patch.get('changes', []), 'sign changes'):
        try:
            event = Mutation.decode(raw)
            before = index.get(event.key)
            if before and before.get('updated', 0) >= event.recorded:
                raise InputError('older sign revision')
            if event.action == 'withdraw':
                index.pop(event.key, None)
            else:
                index[event.key] = event.raw
        except InputError as problem:
            notices.append(str(problem))
    return {'records':list(index.values())}, notices


def health_counts(events, at, horizon):
    lower = max(0, at - horizon)
    admitted = {}
    for event in events:
        try:
            pulse = object_value(event, 'exposure')
            moment = integer(pulse.get('at'), 'exposure time')
            edition = wording(pulse['campaign'], 'campaign key', 80)
            visitor = wording(pulse['actor'], 'unique exposed actor', 80)
            arm = wording(pulse['arm'], 'arm', 64)
            failed = pulse.get('failed', False)
            if type(failed) is not bool:
                continue
        except (InputError, KeyError):
            continue
        if lower <= moment < at and edition and visitor and arm:
            token = (edition, visitor)
            if token not in admitted or (moment, arm, failed) < admitted[token]:
                admitted[token] = (moment, arm, failed)
    counts = defaultdict(Counter)
    errors = Counter()
    for (edition, _), (_, arm, failed) in admitted.items():
        counts[edition][arm] += 1
        errors[edition] += failed
    return {key:dict(value) for key,value in counts.items()}, dict(errors)


def choose_source(frame, query):
    source, _ = read_records(frame.data.get('records', []))
    options = frame.data.get('config', {})
    horizon = integer(options.get('exposure_seconds', 1800), 'exposure horizon', 1, 86400)
    counts, errors = health_counts(frame.data.get('exposures', []), query.at, horizon)
    campaigns = frame.data.get('campaigns', [])
    return fresh(source, query.at), {'campaigns': campaigns, 'exposures':counts, 'failures':errors}


def release_readiness(frame, at):
    conf = frame.data.get('config', {})
    horizon = integer(conf.get('exposure_seconds', 1800), 'validation window',1,86400)
    raw = frame.data.get('exposures', [])
    counts, errors = health_counts(raw, at, horizon)
    seen = {identity:sum(arms.values()) for identity,arms in counts.items()}
    rows_seen = sum(seen.values())
    return {'unique_exposures':rows_seen,'campaign_totals':seen,'recorded_errors':errors,
            'out_of_window_or_repeat':len(raw)-rows_seen}


def verify_delta_timing(effective, events):
    retained = []
    dispatch_notices = []
    for raw in events:
        try:
            pulse = Mutation.decode(raw)
            if pulse.recorded > effective:
                raise InputError(f'{pulse.key}: sign event is ahead of the active clock')
        except InputError as problem:
            dispatch_notices.append(str(problem))
            continue
        retained.append(raw)
    return retained, dispatch_notices
