"""Non-destructive display rules for draft subtitles."""
from unicodedata import category

_END_PUNCTUATION = frozenset(',.!?;:，。！？；：、．…‥｡､﹐﹑﹒﹔﹕﹖﹗،؛؟۔।॥‼⁇⁈⁉')


def ending_punctuation_span(text: str) -> tuple[int, int] | None:
    end = len(text.rstrip())
    while end and (text[end - 1] in "\"'" or category(text[end - 1]) in ('Pe', 'Pf')):
        end -= 1
    start = end
    while start and text[start - 1] in _END_PUNCTUATION:
        start -= 1
    if start == end:
        return None
    cleaned = text[:start] + text[end:]
    return (start, end) if any(not char.isspace() and not category(char).startswith('P') for char in cleaned) else None


def without_ending_punctuation(text: str) -> str:
    span = ending_punctuation_span(text)
    return text[:span[0]] + text[span[1]:] if span else text


def strip_timed_ending(rows):
    """Remove terminal punctuation from tokens without changing their original time slots."""
    span = ending_punctuation_span(''.join(token for token, _, _ in rows))
    if not span:
        return rows
    start, end = span
    cleaned, offset = [], 0
    for token, t0, t1 in rows:
        token_end = offset + len(token)
        if start < token_end and end > offset:
            token = token[:max(0, start - offset)] + token[max(0, end - offset):]
        cleaned.append((token, t0, t1))
        offset = token_end
    return cleaned
