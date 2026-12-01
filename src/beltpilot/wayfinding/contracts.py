from dataclasses import dataclass, field
import json

from ..domain import InputError, integer, wording


@dataclass(frozen=True)
class Continuation:
    """The previous sign issued in the same credential/session conversation."""
    sign_id: str = ''
    route_minutes: int = 0
    issued_at: int = 0

    @property
    def active(self):
        return bool(self.sign_id)


def encode_anchor(sign_id, route_minutes, issued_at):
    if not sign_id:
        return ''
    payload = {'sign_id': sign_id, 'route_minutes': int(route_minutes), 'issued_at': int(issued_at)}
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':'))


def parse_anchor(anchor):
    if not anchor:
        return Continuation()
    try:
        payload = json.loads(anchor)
        if not all(key in payload for key in ('sign_id', 'route_minutes', 'issued_at')):
            return Continuation()
        sign_id = wording(payload.get('sign_id', ''), 'anchor sign', 80)
        route_minutes = integer(payload.get('route_minutes', 0), 'anchor route', 0, 120)
        issued_at = integer(payload.get('issued_at', 0), 'anchor time')
    except (InputError, ValueError, TypeError, AttributeError):
        return Continuation()
    if not sign_id:
        return Continuation()
    return Continuation(sign_id, route_minutes, issued_at)


def walked_minutes(continuation, now, explicit=None):
    """Distance already covered, capped by the issued route length."""
    if explicit is not None:
        covered = integer(explicit, 'walked minutes', 0, 120)
    else:
        covered = max(0, (now - continuation.issued_at) // 60)
    return min(covered, continuation.route_minutes)
