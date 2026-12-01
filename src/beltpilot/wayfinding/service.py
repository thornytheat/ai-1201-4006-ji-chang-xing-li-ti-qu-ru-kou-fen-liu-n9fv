from dataclasses import dataclass

from .contracts import Continuation, encode_anchor, parse_anchor, walked_minutes

__all__ = ['WayfindingVerdict', 'adjudicate', 'to_selection', 'continuation_block',
           'next_anchor', 'encode_anchor', 'parse_anchor', 'walked_minutes', 'Continuation']


@dataclass(frozen=True)
class WayfindingVerdict:
    chosen: object  # SignPlacement or None when manual review is required
    previous: str
    decision: str  # fresh | continue | switch | manual
    reason_code: str
    walked_minutes: int
    remaining_minutes: int
    explanation: str
    switched: bool = False


def integer_route(placement):
    return int(placement.record.indicator_data.get('walk_minutes', 0) or 0)


def _shortest(offers):
    """Best alternative: shortest full route, retrieval order breaks ties."""
    return min(offers, key=lambda offer: (integer_route(offer), offer.record.key)) if offers else None


def adjudicate(query, offers, continuation, frame, primary=None):
    """Decide whether to keep the sign the traveller already follows or re-issue.

    Ranking accounts for the distance already walked: switching only wins when the
    best alternative's full walk is strictly shorter than the remaining walk on the
    current route, so a route that is shorter only from the entrance never forces a
    traveller who has already covered part of the old path to backtrack.

    ``primary`` is the campaign-ranked sign for a conversation's first question; the
    full ``offers`` list is used for continuation arithmetic.
    """
    explicit = query.sign_requirements.get('walked_minutes')
    if not continuation.active:
        chosen = primary if primary is not None else (offers[0] if offers else None)
        if chosen is None:
            return WayfindingVerdict(None, '', 'manual', 'no-eligible-retrieval', 0, 0,
                                     'no eligible sign; transfer to arrivals desk')
        return WayfindingVerdict(chosen, '', 'fresh', 'no-prior-turn', 0,
                                 integer_route(chosen), 'first question in the conversation')

    covered = walked_minutes(continuation, query.at, explicit)
    prior = next((offer for offer in offers if offer.record.key == continuation.sign_id), None)
    if prior is None:
        replacement = _shortest(offers)
        if replacement is None:
            return WayfindingVerdict(None, continuation.sign_id, 'manual', 'prior-sign-withdrawn',
                                     covered, 0,
                                     f'sign {continuation.sign_id} was withdrawn and no replacement is eligible')
        return WayfindingVerdict(replacement, continuation.sign_id, 'switch', 'prior-sign-withdrawn',
                                 covered, integer_route(replacement),
                                 f'sign {continuation.sign_id} was withdrawn; re-issued {replacement.record.key}')

    remaining = max(0, continuation.route_minutes - covered)
    alternatives = tuple(offer for offer in offers if offer.record.key != continuation.sign_id)
    candidate = _shortest(alternatives)
    if candidate is None:
        return WayfindingVerdict(prior, continuation.sign_id, 'continue', 'no-alternative-route',
                                 covered, remaining,
                                 f'continue on {continuation.sign_id}; {remaining} minute(s) remaining')

    candidate_route = integer_route(candidate)
    if candidate_route < remaining:
        saved = remaining - candidate_route
        return WayfindingVerdict(candidate, continuation.sign_id, 'switch', 'switch-saves-walk',
                                 covered, candidate_route,
                                 f'walked {covered} minute(s); {candidate.record.key} saves {saved} minute(s) '
                                 f'against {remaining} minute(s) remaining', switched=True)
    if candidate_route == remaining:
        return WayfindingVerdict(prior, continuation.sign_id, 'continue', 'tie-keep-current',
                                 covered, remaining,
                                 f'{candidate.record.key} ties the {remaining} minute(s) remaining; keeping the '
                                 'current sign avoids a backtrack')
    return WayfindingVerdict(prior, continuation.sign_id, 'continue', 'remaining-route-shorter',
                             covered, remaining,
                             f'continue on {continuation.sign_id}; {remaining} minute(s) remaining beats the '
                             f'{candidate_route} minute(s) alternative {candidate.record.key}')


def to_selection(verdict, fallback):
    """Project the wayfinding decision onto the ranking contract used downstream.

    The experiment ranking supplies the campaign/arm evidence and receipt details;
    wayfinding only overrides the routed sign when the continuation verdict picks one.
    """
    if verdict.chosen is None:
        return type(fallback).absent(verdict.reason_code, continuation=verdict.previous)
    return type(fallback)((verdict.chosen,), fallback.experiment_summary, fallback.cause)


def continuation_block(verdict):
    return {
        'decision': verdict.decision,
        'previous_sign': verdict.previous,
        'reason_code': verdict.reason_code,
        'walked_minutes': verdict.walked_minutes,
        'remaining_minutes': verdict.remaining_minutes,
        'switched': verdict.switched,
        'explanation': verdict.explanation,
    }


def next_anchor(verdict, issued_at):
    if verdict.chosen is None:
        return ''
    return encode_anchor(verdict.chosen.record.key, integer_route(verdict.chosen), issued_at)
