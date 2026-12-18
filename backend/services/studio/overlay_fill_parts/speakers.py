"""Speaker resolution, diarization agreement, and editorial credit helpers for overlay_fill."""
from __future__ import annotations

import re

from backend.services.studio.caption_layout import lines_for, width

_CREDIT_STOP = {'on', 'the', 'a', 'an', 'of', 'about', 'and'}
_HOST_ROLE_RE = re.compile(r'主持|host|interviewer', re.IGNORECASE)


def _of():
    from backend.services.studio import overlay_fill as m
    return m


def _source_line(text: str, limit: int | None = None) -> str:
    """The cue's original, fitted to two source lines. The same line sits under every page of that cue."""
    of = _of()
    if limit is None:
        limit = of._SOURCE_LIMIT
    cleaned = ' '.join(str(text or '').split())
    if not cleaned:
        return ''
    lines = lines_for(cleaned, limit)
    if len(lines) <= 2:
        return '\n'.join(lines)
    budget = limit - width('…')
    second = ''
    for word in ' '.join(lines[1:]).split(' '):
        candidate = f'{second} {word}'.strip()
        if width(candidate) > budget:
            break
        second = candidate
    return f'{lines[0]}\n{second}…' if second else f'{lines[0]}…'


def _speaker_with_at(item) -> dict:
    of = _of()
    return {
        'name': str(of._get(item, 'name', '') or '').strip(),
        'role': str(of._get(item, 'role', '') or '').strip(),
        'at': of._get(item, 'at', 0) or 0,
    }


def _speakers(packaging) -> list[dict]:
    of = _of()
    found = []
    for item in of._get(packaging, 'speakers', []) or []:
        name = str(of._get(item, 'name', '')).strip()
        if not name:
            continue
        found.append({'name': name, 'role': str(of._get(item, 'role', '') or '').strip()})
        if len(found) >= 4:
            break
    return found


def _cue_phrase(cue, text: str, listed: list[str]) -> str:
    """The cue's own phrase, else the first listed phrase inside the cue, else a stable fallback."""
    of = _of()
    from backend.services.studio.caption_layout import LIST_PREFIX
    from backend.services.studio.packaging import _accept_phrase, key_phrase
    text = LIST_PREFIX.sub('', text)
    own = _accept_phrase(str(of._get(cue, 'emphasis', '') or ''), text)
    if own:
        return own
    listed_hit = next((item for item in listed if item in text), '')
    if listed_hit:
        return listed_hit
    return key_phrase(text, str(of._get(cue, 'original', '') or ''))


def _cue_speaker_name(cue, speakers: list[dict], packaging=None) -> str:
    """The cue's own speaker, in the audience's writing. An unnamed line stays unnamed.

    A Latin name on a Chinese video becomes the one CJK guest on the roster. With no Chinese
    form, the Latin name stays: the cover title is not burned in its place. It is not replaced
    with a different person the cue never named.
    """
    of = _of()
    from backend.services.studio.packaging import CJK, LATIN, _cjk_guest_names, _localize_zh_name, _speaker_name
    claimed = _speaker_name(
        str(of._get(cue, 'text', '') or ''),
        of._get(cue, 'start', 0) or 0,
        str(of._get(cue, 'speaker', '') or ''),
        [{'name': item['name'], 'at': of._get(item, 'at', 0) or 0, 'role': item.get('role', '')} for item in speakers],
    )
    if not claimed:
        return ''
    audience = str(of._get(packaging, 'audience_language', '') or '')
    roster = ' '.join(item.get('name', '') for item in speakers if item.get('name'))
    localized = _localize_zh_name(claimed, audience, roster)
    if audience == 'zh' and LATIN.search(claimed) and not CJK.search(claimed):
        if localized:
            return localized
        if _cjk_guest_names(roster):
            return ''
        return claimed
    return localized or claimed


def _transcript_rows(transcript) -> list[tuple]:
    rows = []
    for item in transcript or []:
        speaker = ''
        if isinstance(item, dict):
            try:
                start = float(item.get('start', item.get('start_time', 0)) or 0)
                end = float(item.get('end', item.get('end_time', 0)) or 0)
            except (TypeError, ValueError):
                continue
            text = str(item.get('text') or '')
            speaker = str(item.get('speaker') or '').strip()
        else:
            try:
                start, end, text = float(item[0]), float(item[1]), str(item[2])
            except (TypeError, ValueError, IndexError):
                continue
            if len(item) > 3 and item[3]:
                speaker = str(item[3]).strip()
        if end > start and text.strip():
            rows.append((start, end, text, speaker))
    rows.sort(key=lambda row: (row[0], row[1]))
    return rows


def _turns(rows: list[tuple]) -> list[tuple]:
    """``(start, end, parity, text, explicit name)``. Each ``>>`` starts the next speaker.

    A file that opens without ``>>`` is parity 0. The first ``>>`` is the next speaker.
    """
    parity = -1
    turns = []
    for start, end, text, explicit in rows:
        if explicit:
            turns.append((start, end, None, text, explicit))
            continue
        if text.lstrip().startswith('>>') or parity < 0:
            parity += 1
        turns.append((start, end, parity, text, ''))
    return turns


def _host_parity(turns: list[tuple]) -> int:
    """The side with more questions. With none, the shorter side: the guest talks more."""
    questions = {0: 0, 1: 0}
    durations = {0: 0.0, 1: 0.0}
    for start, end, parity, text, _explicit in turns:
        if parity is None:
            continue
        side = int(parity) % 2
        questions[side] += text.count('?') + text.count('？')
        durations[side] += max(0.0, end - start)
    if questions[0] != questions[1]:
        return 0 if questions[0] > questions[1] else 1
    if durations[0] != durations[1]:
        return 0 if durations[0] < durations[1] else 1
    return 0


def _diarized_name(cue_start: float, cue_end: float, word_timing, speakers: list[dict]) -> str:
    """A word or segment ``speaker`` that is already a roster name. Empty when there is none."""
    if not word_timing:
        return ''
    from backend.services.studio.packaging import _HOST_NAMES
    roster = {str(person.get('name') or '').strip() for person in speakers}
    roster.discard('')
    totals: dict[str, float] = {}
    for segment in word_timing:
        if not isinstance(segment, dict):
            continue
        words = segment.get('words')
        if not isinstance(words, list):
            words = [segment] if 'start' in segment else []
        segment_name = str(segment.get('speaker') or '').strip()
        for word in words:
            if not isinstance(word, dict):
                continue
            name = str(word.get('speaker') or segment_name).strip()
            if name not in roster and name not in _HOST_NAMES and name.lower() not in {item.lower() for item in _HOST_NAMES}:
                continue
            try:
                start, end = float(word['start']), float(word['end'])
            except (KeyError, TypeError, ValueError):
                continue
            overlap = min(cue_end, end) - max(cue_start, start)
            if overlap > 0:
                totals[name] = totals.get(name, 0.0) + overlap
    if not totals:
        return ''
    return max(totals, key=totals.get)


def _names_agree(model_name: str, evidence: str, speakers: list[dict]) -> str:
    """Show a name only when the model and the transcript name the same person.

    A blank model does not contradict a guest turn, so the single guest is shown.
    A guest name on a host turn is dropped: a wrong label is worse than none.
    """
    of = _of()
    from backend.services.studio.packaging import _HOST_NAMES
    evidence = str(evidence or '').strip()
    model_name = str(model_name or '').strip()
    if not evidence:
        return ''

    def hostish(name: str) -> bool:
        return bool(name) and (name in _HOST_NAMES or name.lower() in {item.lower() for item in _HOST_NAMES})

    if hostish(evidence):
        return model_name if hostish(model_name) else ''
    guests = of._guest_names(speakers)
    if evidence not in guests and evidence not in {person.get('name') for person in speakers}:
        return ''
    if not model_name or model_name == evidence:
        return evidence
    return ''


def _agree_speaker(model_name: str, cue_start: float, cue_end: float, transcript, speakers: list[dict], word_timing) -> str:
    """The label is the name the model and the transcript both support. Otherwise none.

    Transcript turns come from ``>>`` or from a diarized ``speaker`` on the words.
    Without either, the model's name is not shown.
    """
    of = _of()
    from backend.services.studio.packaging import _HOST_NAMES
    diarized = of._diarized_name(cue_start, cue_end, word_timing, speakers)
    if diarized:
        return of._names_agree(model_name, diarized, speakers)
    rows = of._transcript_rows(transcript)
    if not any(explicit or text.lstrip().startswith('>>') for _start, _end, text, explicit in rows):
        # No turn markers: nothing tells the host's lines from the guest's. Show no name.
        return ''
    turns = of._turns(rows)
    if not turns:
        return ''
    best = None
    best_len = 0.0
    for turn in turns:
        overlap = min(cue_end, turn[1]) - max(cue_start, turn[0])
        if overlap > best_len:
            best_len = overlap
            best = turn
    if best is None or best_len <= 0:
        return ''
    if best[4]:
        return of._names_agree(model_name, best[4], speakers)
    host_side = of._host_parity(turns)
    role_host = best[2] is not None and int(best[2]) % 2 == host_side
    host_lower = {item.lower() for item in _HOST_NAMES}
    is_declared_host = bool(model_name) and (
        model_name in _HOST_NAMES
        or model_name.lower() in host_lower
        or any(
            str(person.get('name') or '').strip() == model_name
            and _HOST_ROLE_RE.search(str(person.get('role') or ''))
            for person in speakers
        )
    )
    if role_host:
        return model_name if is_declared_host else ''
    guests = of._guest_names(speakers)
    if len(guests) == 1 and (not model_name or model_name == guests[0]):
        return guests[0]
    if model_name in guests or (len(turns) == 1 and is_declared_host):
        return model_name
    return ''


def _deck_line(packaging) -> str:
    """The model's deck only. A clipped first sentence is not a deck."""
    of = _of()
    deck = str(of._get(packaging, 'deck', '') or '').strip()
    return deck[:80] if deck else ''


def _guest_names(speakers: list[dict]) -> list[str]:
    from backend.services.studio.packaging import _HOST_NAMES
    host_lower = {item.lower() for item in _HOST_NAMES}
    names = []
    for person in speakers:
        name = str(person.get('name') or '').strip()
        role = str(person.get('role') or '').strip()
        if not name or name in _HOST_NAMES or name.lower() in host_lower:
            continue
        if role and _HOST_ROLE_RE.search(role):
            continue
        names.append(name)
    return names


def _guest_credit(speakers: list[dict]) -> str:
    """GUEST · ROLE, or the guest alone; nothing when the guest is not known."""
    of = _of()
    guests = [person for person in speakers if person.get('name') in of._guest_names(speakers)]
    if len(guests) != 1:
        return ''
    name = str(guests[0].get('name') or '').strip()
    role = str(guests[0].get('role') or '').strip()
    return f'{name} · {role}' if role and role not in name else name


def _issue_line(packaging, speakers: list[dict]) -> str:
    """The model's show and date; without one, the guest's interview, so the footer is a line."""
    of = _of()
    if of._get(packaging, 'issue_enabled', True) is False:
        return ''
    issue = str(of._get(packaging, 'issue', '') or '').strip()
    if issue:
        return issue
    guests = of._guest_names(speakers)
    if len(guests) != 1:
        return ''
    audience = str(of._get(packaging, 'audience_language', '') or '').strip().lower()
    if audience == 'en':
        return f'{guests[0]} · Interview'
    return f'{guests[0]} 访谈'


def _caps_credit(deck: str, speakers: list[dict], title_lines: list[str] | None = None) -> str:
    """TOPIC · SPEAKER under the magazine headline.

    "Jensen Huang on the five-layer cake" becomes FIVE-LAYER CAKE · JENSEN HUANG.
    A long spoken sentence is shortened to its last few words. With no deck, the line is the
    title and the guest, not that spoken sentence.
    """
    of = _of()
    if not deck:
        # dad_suit e: the headline printed again as its own byline. The guest is the byline.
        return of._guest_credit(speakers)
    text = ' '.join(deck.split())
    named = re.match(r'^(.+?)\s+on\s+(.+)$', text, flags=re.IGNORECASE)
    if named and re.search(r'[A-Za-z]', named.group(1)):
        who = named.group(1).strip()
        topic_words = [word for word in named.group(2).split() if word]
        while topic_words and topic_words[0].lower().strip('.,') in _CREDIT_STOP:
            topic_words = topic_words[1:]
        topic = ' '.join(topic_words[-4:] if len(topic_words) > 4 else topic_words).upper()
        return f'{topic} · {who.upper()}' if topic else who.upper()
    titled = ' '.join(title_lines or [])
    name = ''
    for person in speakers:
        if person['name'] and person['name'] in titled:
            name = person['name']
            break
    if not name and speakers:
        name = speakers[0]['name']
    words = [word for word in text.replace('·', ' ').split() if word]
    if name:
        dropped = {part.lower() for part in name.split()}
        words = [word for word in words if word.lower() not in dropped]
    while words and words[0].lower().strip('.,') in _CREDIT_STOP:
        words = words[1:]
    topic = ' '.join(words[-4:] if len(words) > 4 else words).upper()
    if name and any('A' <= ch <= 'z' for ch in name):
        shown = name.upper()
    else:
        shown = name
    if not topic:
        return shown
    if not shown or shown.lower() in topic.lower():
        return topic
    return f'{topic} · {shown}'
