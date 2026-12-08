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
