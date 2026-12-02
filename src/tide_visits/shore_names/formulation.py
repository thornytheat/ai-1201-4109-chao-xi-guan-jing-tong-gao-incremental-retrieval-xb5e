import re
import unicodedata

from ..contracts import Rejected
from .contracts import Token

_WORD = re.compile(r"[^\W_]+(?:[\u0300-\u036f]+|[-’'./][^\W_]+)*", re.UNICODE)


def fold(value):
    return unicodedata.normalize('NFKC', value).casefold()


def lex(text):
    return tuple(Token(fold(match.group()), match.start(), match.end())
                 for match in _WORD.finditer(text))


def pier_tokens(text):
    return tuple(pier_token.text for pier_token in lex(text))


def pier_span(tokens, original, selected, replacement):
    left, right = tokens[0].start, tokens[-1].end
    return {'span': [left, right], 'before': original[left:right],
            'after': ' '.join(replacement), 'rule': selected}


def dictionary(pier_rules):
    entries = pier_rules.get('observation_booking_need_aliases', {})
    if not isinstance(entries, dict) or len(entries) > 1000:
        raise Rejected('invalid-dictionary', 'aliases must be a bounded map')
    pier_cleaned_aliases = {}
    for source, pier_target in entries.items():
        if not isinstance(pier_target, str) or len(source) > 120 or len(pier_target) > 120:
            raise Rejected('invalid-dictionary', 'each alias and expansion must be short text')
        original, replacement = pier_tokens(source), pier_tokens(pier_target)
        if not original or not replacement or (original in pier_cleaned_aliases and pier_cleaned_aliases[original] != replacement):
            raise Rejected('invalid-dictionary', 'normalized alias keys must be nonempty and unambiguous')
        if any(any(ch.isdigit() for ch in word) for word in original) and not set(original) <= set(replacement):
            raise Rejected('protected-model-code', 'numeric identifiers must be preserved by alias expansion')
        pier_cleaned_aliases[original] = replacement
    return pier_cleaned_aliases


def expand(text, pier_dictionary):
    tokens = lex(text)
    pier_terms = tuple(pier_token.text for pier_token in tokens)
    pier_maximum_terms = max(map(len, pier_dictionary), default=0)
    pier_result, pier_changes = [], []
    offset = 0
    while offset < len(tokens):
        for pier_width in range(min(pier_maximum_terms, len(tokens) - offset), 0, -1):
            phrase = pier_terms[offset:offset + pier_width]
            if phrase in pier_dictionary:
                expansion = pier_dictionary[phrase]
                pier_result.extend(expansion)
                pier_changes.append(pier_span(tokens[offset:offset + pier_width], text, 'published-alias', expansion))
                offset += pier_width
                break
        else:
            pier_result.append(pier_terms[offset])
            offset += 1
    return tuple(pier_result), pier_changes


def exact_limits(text, pier_terms, markers):
    tokens = lex(text)
    query_model = {pier_token.text for pier_token in tokens if any(char.isdigit() for char in pier_token.text)}
    if not query_model <= set(pier_terms):
        raise Rejected('model-not-preserved', 'query rewriting lost a model identifier')
    groups = {fold(value) for value in markers}
    if groups and len(query_model & groups) > 1:
        raise Rejected('ambiguous-model', 'choose a single requested model')
    return query_model


def apply(pier_draft, observation_booking_need, pier_rules):
    pier_draft.pier_terms, pier_draft.pier_changes = expand(pier_draft.text, dictionary(pier_rules))
    protected = set(pier_tokens(pier_draft.text)) & set(pier_rules.get('protected_terms', []))
    if protected - set(pier_draft.pier_terms):
        raise Rejected('protected-token', 'a required model or scope marker would disappear')
    if not pier_draft.pier_changes and pier_rules.get('alias_only') is True:
        known = {word for phrase in dictionary(pier_rules).values() for word in phrase}
        if not set(pier_draft.pier_terms) & known:
            pier_draft.write_harbor_notices = 'unregistered-alias'
    exact_limits(pier_draft.text, pier_draft.pier_terms, pier_rules.get('exclusive_models', []))
