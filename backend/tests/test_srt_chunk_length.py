"""Long videos are cut into chunks of about the same length, from the first hour to the last."""
from backend.utils.text_processor import TextProcessor


def _srt_time(seconds):
    return f'{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d},000'


def _cues(hours, start=0):
    """A 3-second cue every 4 seconds, so every cue is followed by a pause."""
    return [
        {'start_time': _srt_time(second), 'end_time': _srt_time(second + 3), 'text': 'x', 'index': index}
        for index, second in enumerate(range(start, start + hours * 3600, 4), 1)
    ]


def _minutes(chunks):
    seconds = TextProcessor.time_to_seconds
    return [(seconds(chunk['end_time']) - seconds(chunk['start_time'])) / 60 for chunk in chunks]


def test_chunks_of_a_long_video_keep_their_length():
    cues = _cues(8)
    chunks = TextProcessor().chunk_srt_data(cues, interval_minutes=30)

    assert all(27 <= minutes <= 33 for minutes in _minutes(chunks)[:-1])
    assert len(chunks) == 18
    assert [cue for chunk in chunks for cue in chunk['srt_entries']] == cues


def test_a_break_longer_than_a_chunk_starts_a_new_one():
    first, second = _cues(1), _cues(2, start=3 * 3600)
    chunks = TextProcessor().chunk_srt_data(first + second, interval_minutes=30)

    assert all(minutes <= 33 for minutes in _minutes(chunks))
    assert [cue for chunk in chunks for cue in chunk['srt_entries']] == first + second
