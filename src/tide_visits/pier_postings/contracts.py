from dataclasses import dataclass
from collections import Counter
import math
import re
import unicodedata

from ..contracts import BoardwalkBulletinMatch, Rejected

INDEXABLE = ('bulletin_heading', 'boardwalk_bulletin_terms', 'boardwalk_bulletin_facets', 'text', 'channel')


def pier_terms(text):
    pier_tokens = unicodedata.normalize('NFKC', text).casefold()
    return tuple(re.findall(r"[^\W_]+(?:[-’'./][^\W_]+)*", pier_tokens))


def index_boardwalk_bulletin(raw):
    counter = Counter()
    for field in INDEXABLE:
        value = raw.get(field, '')
        if isinstance(value, str) and len(value) <= 16_000:
            counter.update(pier_terms(value))
        elif isinstance(value, list) and len(value) <= 100:
            for phrase in value:
                if isinstance(phrase, str) and len(phrase) <= 240:
                    counter.update(pier_terms(phrase))
    return counter


@dataclass(frozen=True)
class BoardwalkBulletinRecall:
    pier_matches: tuple[BoardwalkBulletinMatch, ...]
    indexed: int
    malformed: int


@dataclass(frozen=True)
class BoardwalkBulletinIndex:
    boardwalk_bulletin_records: dict[str, dict]
    pier_terms: dict[str, dict[str, int]]
    lengths: dict[str, int]
    bad: int

    @classmethod
    def pier_scope(cls, boardwalk_bulletin_records, postings):
        valid = {boardwalk_bulletin['id']: boardwalk_bulletin for boardwalk_bulletin in boardwalk_bulletin_records if isinstance(boardwalk_bulletin.get('bulletin_heading'), str) and boardwalk_bulletin['bulletin_heading'].strip()}
        masked = {}
        lengths = dict.fromkeys(valid, 0)
        for word, frequency in postings.items():
            pier_visible = {key: count for key, count in frequency.items() if key in valid}
            if pier_visible:
                masked[word] = pier_visible
                for key, count in pier_visible.items():
                    lengths[key] += count
        return cls(valid, masked, lengths, len(boardwalk_bulletin_records) - len(valid))


def permitted_sources(boardwalk_bulletin_records, pier_criteria, pier_rules):
    pier_requested = pier_criteria.observation_booking_need.options.get('boardwalk_bulletin_sources')
    known = pier_rules.get('boardwalk_bulletin_sources')
    if known is not None and (not isinstance(known, list) or any(not isinstance(value, str) for value in known)):
        raise Rejected('invalid-sources', 'published sources must be a list of names')
    if pier_requested is not None and (not isinstance(pier_requested, list) or any(not isinstance(value, str) for value in pier_requested)):
        raise Rejected('invalid-sources', 'sources must be a list of names')
    if pier_requested is not None and known is not None and not set(pier_requested) <= set(known):
        raise Rejected('unregistered-source', 'requested source is outside the catalog')
    if pier_requested is None:
        return boardwalk_bulletin_records
    selected = set(pier_requested)
    return tuple(boardwalk_bulletin for boardwalk_bulletin in boardwalk_bulletin_records if boardwalk_bulletin.get('boardwalk_bulletin_publisher', 'operations') in selected)


def checked_pier_matches(collected):
    seen = set()
    for match in collected:
        if match.key in seen:
            raise Rejected('duplicate-candidate', 'multiple recall results used the same key', 500)
        if not math.isfinite(match.pier_score) or match.pier_score < 0:
            raise Rejected('invalid-candidate-score', 'recall produced an invalid score', 500)
        seen.add(match.key)
        yield match
