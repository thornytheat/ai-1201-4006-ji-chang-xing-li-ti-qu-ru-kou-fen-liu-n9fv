from pathlib import Path
import json
import time

from .domain import ArrivalVisitor, InputError, RevisionConflict, fingerprint, integer, object_value, rows, wording
from .ledger import ExposureRegister
from .arrival_identity import service as intake
from .terminal_campaigns import service as sources
from .belt_signage import service as recall
from .opening_checks import service as gate
from .traffic_breaker import service as order
from .sign_assignment import service as dispatch
from .wayfinding import service as wayfinding
from .wayfinding.contracts import parse_anchor


class ReclaimDesk:
    def __init__(self, storage, clock=None):
        self.store = ExposureRegister(storage)
        self.clock = clock or (lambda: int(time.time()))

    def publish(self, envelope):
        submitted = object_value(envelope, 'publication')
        at = integer(submitted.get('effective', self.clock()), 'effective')
        expected = integer(submitted.get('expected_cursor'), 'expected_cursor')
        changes = object_value(submitted.get('patch'), 'patch')
        frame = self.store.publish(expected,at, lambda state: sources.assemble(state,changes,at))
        return {'cursor':frame.campaign_revision.cursor,'generation':frame.campaign_revision.generation, 'digest':frame.campaign_revision.digest,
                'quarantined':sources.quarantine_summary(frame)}

    def seed(self, fixture):
        if not self.store.status()['cursor']:
            initial = {'expected_cursor':0,'effective':fixture['effective'],'patch':fixture['initial']}
            try:
                self.publish(initial)
            except RevisionConflict:
                if not self.store.status()['cursor']:
                    raise
        return self.store.status()

    def rollback(self, envelope):
        request = object_value(envelope, 'rollback')
        frame = self.store.rollback(request.get('expected_cursor'),request.get('effective',self.clock()),
                                    request.get('generation'))
        return {'cursor':frame.campaign_revision.cursor,'digest':frame.campaign_revision.digest,'generation':frame.campaign_revision.generation}

    def _read(self, raw, actor):
        envelope = object_value(raw, 'request')
        now = self.clock()
        at = integer(envelope.get('at', now), 'as-of time')
        if not actor.operator and at != now:
            raise InputError('only operators can replay a historical or future view')
        frame, head = self.store.frame(at)
        visibility = fingerprint((actor.key, sorted(actor.roles), actor.operator))
        session = wording(envelope.get('session', ''),'session',80)
        turn = integer(envelope.get('turn',0),'turn')
        anchor = ''
        if session and turn:
            anchor = self.store.contextual_hint(actor.key,session,turn,head,visibility)
        continuation = parse_anchor(anchor)
        query = intake.preflight(envelope,actor,frame,now,anchor)
        entry = sources.resolve(frame,query)
        admitted, denials = gate.filter_records(query,entry,frame)
        offers = recall.retrieve(query,entry,admitted,frame)
        return query, frame, entry, admitted, denials, offers, visibility, continuation

    def decide(self, raw, actor):
        query, frame, entry, admitted, denials, offers, visibility, continuation = self._read(raw, actor)
        choice = order.rank(query,offers,entry,frame)
        primary = choice.routed_signs[0] if choice.routed_signs else None
        verdict = wayfinding.adjudicate(query, offers, continuation, frame, primary=primary)
        chosen = wayfinding.to_selection(verdict, choice)
        overview = recall.compare_recall(query,offers)
        overview['index_digest'] = recall.index_identity(entry,admitted)
        payload, _ = dispatch.finalize(query,chosen,entry,frame,overview,denials)
        payload['continuation'] = wayfinding.continuation_block(verdict)
        request_id = dispatch.receipt_identity(raw,query,entry.campaign_revision)
        receipt = dispatch.seal_receipt(payload,request_id)
        # A manual-review turn issues no sign; record an empty anchor so the next
        # question does not chain to the sign from before the handoff.
        if query.session and receipt['status'] == 'manual-review':
            next_anchor = ''
        else:
            next_anchor = wayfinding.next_anchor(verdict,query.at) if query.session else ''
        next_turn = (query.session,query.turn,visibility,next_anchor) if query.session else None
        return self.store.record(actor.key,request_id,entry.campaign_revision,receipt,next_turn)

    def batch(self, body, actor):
        submitted = rows(body, 'queries', 30)
        if any(not isinstance(row, dict) or row.get('session') for row in submitted):
            raise InputError('batch requires independent query objects')
        # Pin the server clock once for the batch. Every row still computes its own
        # candidate features, permission set and term contributions.
        point = self.clock()
        fixed = ReclaimDesk.__new__(ReclaimDesk)
        fixed.store = self.store
        fixed.clock = lambda: point
        replies = [fixed.decide(request, actor) for request in submitted]
        return {'results':replies,'reconciliation':dispatch.replay_summary(replies)}

    def diagnostics(self, raw, actor):
        if not actor.operator:
            raise InputError('diagnostics require operator role')
        query, frame, state, allowed, denials, offers, _, continuation = self._read(raw,actor)
        assigned = order.rank(query,offers,state,frame)
        primary = assigned.routed_signs[0] if assigned.routed_signs else None
        verdict = wayfinding.adjudicate(query, offers, continuation, frame, primary=primary)
        gate_info = gate.inspect_gate(query,state,frame)
        gate_info['active_withdrawals'] = gate.hold_overview(frame,query.at)
        gate_info['totals'] = gate.exclusion_counts(state,allowed,denials)
        return {'intake':intake.inspect(raw,actor,frame,query.at),'source':sources.inventory(frame,query),
                'gate':gate_info,'recall':recall.diagnose(query,state,allowed,frame),
                'ranking':order.explain_order(offers,assigned,query.limit),
                'continuation':wayfinding.continuation_block(verdict),
                'released_cursor':frame.campaign_revision.cursor}


def fixture_at(source):
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    return object_value(data, 'demonstration data')


def sample_actor(data):
    return ArrivalVisitor(data['actor'],frozenset(data['roles']),True)
