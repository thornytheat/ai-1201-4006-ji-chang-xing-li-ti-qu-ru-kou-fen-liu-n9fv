from dataclasses import dataclass
from ..domain import InputError, integer, rows, terms, wording


@dataclass(frozen=True)
class Expansion:
    words: tuple[str, ...]
    arrival_notes: tuple[str, ...]

    @classmethod
    def keep(cls, original, *messages):
        return cls(terms(original), messages)

    def extend(self, *words):
        return Expansion(tuple(dict.fromkeys((*self.words, *words))), self.arrival_notes)


@dataclass(frozen=True)
class Window:
    start: int
    stop: int

    @classmethod
    def parse(cls, values, label):
        pair = rows(values, label, 2)
        if len(pair) != 2:
            raise InputError(f'{label}: expected two endpoints')
        left, right = (integer(value, label) for value in pair)
        if left >= right:
            raise InputError(f'{label}: start precedes stop')
        return cls(left, right)

    def intersects(self, other):
        return self.start < other.stop and other.start < self.stop

    def overlap(self, other):
        return max(0, min(self.stop, other.stop) - max(self.start, other.start))


def configured(frame, key):
    value = frame.data.get('config', {}).get(key, {})
    if not isinstance(value, dict):
        raise InputError(f'{key}: expected configuration mapping')
    return value


def cleaned_words(items, label):
    return tuple(word for item in rows(items, label, 24) for word in terms(wording(item, label, 100)))


@dataclass(frozen=True)
class QueryBudget:
    text_tokens: int
    expanded_tokens: int
    cross_zone: bool

    @classmethod
    def for_search(cls, frame):
        raw = configured(frame, 'query_budget')
        return cls(integer(raw.get('text_tokens', 100), 'max raw terms', 1, 200),
                   integer(raw.get('expanded_tokens', 180), 'max rewritten terms', 1, 400),
                   raw.get('cross_zone', True) is True)

    def enforce(self, query, expansion, original_count):
        if original_count > self.text_tokens:
            raise InputError('query has too many source terms')
        if len(expansion.words) > self.expanded_tokens:
            raise InputError('rewritten search exceeds term budget')
        zone = query.sign_requirements.get('zone','')
        if not self.cross_zone and zone and f'zone:{zone}' not in query.actor.roles:
            raise InputError('request zone is outside actor scope')


from ..domain import bounded_range, classified_labels, number, working_window


def operating_context(submitted):
    checked = dict(submitted)
    if 'language' in submitted:
        language = submitted['language']
        checked['language'] = wording(language, 'language', 24)
    if 'channel' in submitted:
        channel = submitted['channel']
        checked['channel'] = wording(channel, 'channel', 60)
    if 'segments' in submitted:
        segments = submitted['segments']
        checked['segments'] = classified_labels(segments, 'segments', 24)
    if 'device' in submitted:
        device = submitted['device']
        checked['device'] = wording(device, 'device', 80)
    if 'duration' in submitted:
        duration = submitted['duration']
        checked['duration'] = integer(duration, 'duration', 1, 100000)
    if 'max_walk_minutes' in submitted:
        max_walk_minutes = submitted['max_walk_minutes']
        checked['max_walk_minutes'] = integer(max_walk_minutes, 'max walk minutes', 0, 120)
    if 'walked_minutes' in submitted:
        checked['walked_minutes'] = integer(submitted['walked_minutes'], 'walked minutes', 0, 120)
    if 'terminal' in submitted:
        terminal = submitted['terminal']
        checked['terminal'] = wording(terminal, 'terminal', 24)
    return checked
