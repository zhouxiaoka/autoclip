"""Project scene-local solver evidence onto the concatenated overlay clock."""


def _finite(value):
    return type(value) in (int, float) and 0 <= value < 1e9


def _region(box):
    if not isinstance(box, dict):
        return None
    if 'left' in box:
        keys = ('left', 'top', 'right', 'bottom')
        x, y, right, bottom = (box.get(k) for k in keys)
        if not all(_finite(v) for v in (x, y, right, bottom)) or not (x < right <= 1 and y < bottom <= 1):
            return None
        return dict(zip(keys, (x, y, right, bottom)))
    x, y, w, h = (box.get(k) for k in ('x', 'y', 'w', 'h'))
    if not all(_finite(v) for v in (x, y, w, h)) or not (0 < w <= 1-x+1e-8 and 0 < h <= 1-y+1e-8):
        return None
    return dict(x=x, y=y, w=w, h=h)


def landscape_shots(scenes, duration):
    """Only pass normalized geometry and enumerated layout hints, never transcript or identity."""
    from backend.services.studio.overlay_fill import _get

    result = []
    offset = 0.0
    for scene in scenes or ():
        length = max(0., _get(scene, 'end', 0) - _get(scene, 'start', 0))
        start = offset
        offset += length
        if _get(scene, 'framing_adjusted', False) or _get(scene, 'framing_source', None) == 'manual':
            continue
        last = 0
        for state in _get(scene, 'shot_states', None) or ():
            if not isinstance(state, dict):
                continue
            lo, hi = state.get('shot_start'), state.get('shot_end')
            if not _finite(lo) or not _finite(hi):
                continue
            hi = min(hi, length, duration - start)
            if lo >= hi:
                continue
            if lo < last or len(result) >= 2400:
                return []  # Ambiguous clock or excessive metadata. Keep ordinary subtitles.
            last = hi
            item = dict(shot_start=round(start + lo, 6), shot_end=round(start + hi, 6))
            count = state.get('person_count')
            if count in ('none', 'solo', 'duo', 'group'):
                item['person_count'] = count
            role = state.get('narrative_role')
            if role in ('speaking', 'reaction', 'demo_slide', 'establishing', 'demo'):
                item['narrative_role'] = role
            box = _region(state.get('subject_union'))
            if box:
                item['subject_union'] = box
            regions = state.get('protected_regions', [])
            if not isinstance(regions, list) or len(regions) > 32:
                continue
            item['protected_regions'] = [rect for r in regions if (rect := _region(r))]
            if len(regions) != len(item['protected_regions']) or state.get('protection_known') is False:
                item['protection_known'] = False
            result.append(item)
    return result
