from dataclasses import replace
from ..domain import InputError, make_query, tokens
from .interpretation import diagnostics, interpret
from .contracts import QueryBudget, operating_context


def prepare(raw, actor, frame, now, hint=''):
    base = make_query(raw, actor, now, context_transform=operating_context)
    spans = tokens(base.text)
    interpretation, enriched = interpret(base, frame, hint)
    QueryBudget.for_search(frame).enforce(base, interpretation, len(spans))
    sign_requirements = dict(enriched)
    sign_requirements['_source_spans'] = [[piece.start, piece.end] for piece in spans]
    return replace(base, arrival_terms=interpretation.words,
                   arrival_notes=interpretation.arrival_notes, sign_requirements=sign_requirements)


def inspect(raw, actor, frame, now):
    result = prepare(raw, actor, frame, now)
    return {
        'search_terms': result.arrival_terms,
        'notes': result.arrival_notes,
        'source_spans': result.sign_requirements['_source_spans'],
        'requested_at': result.at,
        'edition_digest': frame.campaign_revision.digest,
        'interpretation':diagnostics(result, frame),
    }


def preflight(raw, actor, frame, now, hint=''):
    query = prepare(raw, actor, frame, now, hint)
    info = diagnostics(query, frame)
    if not info.get('fits_question_budget', True):
        raise InputError('too many independent questions for one decision')
    return query
