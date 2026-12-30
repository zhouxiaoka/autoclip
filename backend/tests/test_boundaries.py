"""Clip boundaries land on complete sentences and complete thoughts (no model calls)."""
import pytest

from backend.services.studio import boundaries as b

# Shaped like real Dwarkesh/YC subtitles: rows are half sentences.
ROWS = [
    (100.0, 104.0, 'So I will basically tell you where I think we are.'),
    (104.0, 108.0, 'But let me ask it in a very specific question so that we can'),
    (108.0, 112.0, 'figure out exactly what kinds of capabilities matter.'),
    (112.0, 116.0, 'I think that is dependent on several things. One,'),
    (116.0, 120.0, 'that is dependent on computer use getting good enough.'),
    (120.0, 124.0, 'It seems like'),
    (124.0, 128.0, 'we have different definitions of a genius.'),
]


def test_end_inside_a_row_cuts_at_its_sentence_end():
    start, end = b.sentence_bounds(ROWS, 104.0, 116.0)  # pipeline ended after "several things. One,"
    assert start == 104.0 and 114.5 < end < 116.0      # keeps "…several things." and drops "One,"


def test_a_row_that_ends_with_a_new_sentence_is_cut_before_it():
    rows = [(0.0, 4.0, 'We have thought carefully about this.'),
            (4.0, 8.0, "That's what I mean when I say we're responsible. It seems like"),
            (9.0, 13.0, 'we have different definitions of a genius.')]
    _, end = b.sentence_bounds(rows, 0.0, 8.0)
    assert 6.5 < end < 8.0  # after "responsible.", not on "It seems like"


def test_a_start_on_the_tail_of_a_sentence_begins_at_the_next_one():
    rows = [(0.0, 4.0, 'so it is about more than'),
            (4.0, 8.0, 'white collar work. And so it might be more productive'),
            (8.0, 12.0, 'to talk about what the models can do.')]
    start, _ = b.sentence_bounds(rows, 4.0, 12.0)
    assert 5.0 < start < 6.5  # begins at "And so", not "white collar work."


def test_the_next_question_is_not_left_at_the_end():
    rows = [(0.0, 4.0, 'Games will go beyond film.'), (4.0, 8.0, 'That is why I joined the industry.'),
            (8.0, 11.0, 'Which director influenced you most?')]
    _, end = b.sentence_bounds(rows, 0.0, 11.0)
    assert end < 8.5


@pytest.mark.parametrize('statement, question', [
    ('لهذا السبب تركت عملي.', 'متى اتخذت هذا القرار؟'),                 # Arabic
    ('به همین دلیل کارم را رها کردم.', 'چه زمانی این تصمیم را گرفتید؟'),  # Persian
    ('اسی لیے میں نے نوکری چھوڑ دی۔', 'آپ نے یہ فیصلہ کب کیا؟'),          # Urdu
])
def test_the_next_question_is_dropped_when_it_ends_with_the_arabic_question_mark(statement, question):
    rows = [(0.0, 4.0, statement), (4.0, 8.0, statement), (8.0, 11.0, question)]
    _, end = b.sentence_bounds(rows, 0.0, 11.0)
    assert end < 8.5


@pytest.mark.parametrize('sentence, opening', [
    ('इसी वजह से मैंने नौकरी छोड़ी।', 'उसके बाद मैंने'),       # Hindi
    ('اسی لیے میں نے نوکری چھوڑ دی۔', 'اس کے بعد میں نے'),   # Urdu
    ('متى اتخذت هذا القرار؟', 'بعد ذلك بدأت'),                # Arabic
])
def test_sentence_marks_of_arabic_script_and_devanagari_end_a_sentence(sentence, opening):
    rows = [(0.0, 4.0, sentence), (4.0, 8.0, f'{sentence} {opening}'), (8.0, 12.0, sentence)]
    has_punct = b.punctuated(rows)
    assert b.ends_sentence(rows, 0, has_punct) and not b.ends_sentence(rows, 1, has_punct)
    assert b._end_cut(rows, 1, 8.0, has_punct) == (1, len(sentence))
    assert b._start_cut(rows, 1, 4.0, has_punct) == (1, 0)


def test_a_hindi_clip_is_not_extended_past_its_finished_sentence():
    rows = [(i * 4.0, i * 4.0 + 4.0, 'इसी वजह से मैंने नौकरी छोड़ी।') for i in range(8)]
    assert b.sentence_bounds(rows, 4.0, 12.0) == (4.0, 12.0)


def test_urdu_marks_count_as_punctuation():
    # Otherwise short breaths are taken for sentence ends, as in a transcript without punctuation.
    assert b.punctuated([(0.0, 2.0, 'اسی لیے،'), (2.0, 4.0, 'میں نے نوکری چھوڑ دی۔')])


@pytest.mark.parametrize('comma', ['،', ',', '，'])
def test_commas_alone_do_not_turn_off_the_pause_fallback(comma):
    rows = [(0.0, 5.0, f'لهذا السبب{comma} تركت عملي'), (7.0, 12.0, 'كان ذلك صعبا'), (14.0, 19.0, 'بعد ذلك بدأت')]
    assert b.sentence_bounds(rows, 7.0, 12.0) == (7.0, 12.4)


@pytest.mark.parametrize('text, gaps', [
    ('متى اتخذت هذا القرار؟', [(8.0, 10.0)]),                            # the next breath is after the question
    ('متى اتخذت هذا القرار؟ قبل عامين', [(6.8, 7.4)]),                   # the same, inside a row
    ('متى اتخذت هذا القرار؟ قبل عامين', [(5.0, 5.2), (8.0, 10.0)]),      # a long pause follows the question
])
def test_an_end_is_not_extended_over_a_question_with_the_arabic_question_mark(text, gaps):
    rows = [(0.0, 5.0, 'لهذا السبب تركت عملي.'), (5.0, 8.0, text), (10.0, 14.0, 'كان الأمر صعبا.')]
    _, end = b.sentence_bounds(rows, 0.0, 5.0, lambda lo, hi: gaps)
    assert end <= 5.4


@pytest.mark.parametrize('first, second', [
    ('لهذا السبب تركت عملي.', 'كان ذلك صعبا. متى حدث؟'),  # Arabic
    ('پہلا جواب۔', 'یہ جواب ہے۔ کب ہوا؟'),                 # Urdu
    ('That is why I left.', 'It was hard. When was it?'),
    ('That is why I left.', 'It was hard. >> Go on.'),
])
def test_an_end_inside_a_row_is_not_extended_over_the_question_that_follows_it(first, second):
    rows = [(0.0, 5.0, first), (5.0, 8.0, second), (12.0, 16.0, first)]
    _, end = b.sentence_bounds(rows, 0.0, 5.0, lambda lo, hi: [(6.7, 7.3), (8.0, 10.0)])
    assert end == 7.0


@pytest.mark.parametrize('before, start', [
    ('قال لي هذا كلام طويل؟»', 5.0),
    ('قال لي هذا كلام طويل.»', 5.0),
    ('یہ لمبی بات ہے۔»', 5.0),
    ('ذهبنا إلى «القاهرة»', 7.5),  # a quoted name does not end the sentence
])
def test_a_start_after_a_closing_guillemet_keeps_its_first_sentence(before, start):
    rows = [(0.0, 5.0, before), (5.0, 10.0, 'الجملة الأولى هنا. الجملة الثانية هنا.')]
    assert b.sentence_bounds(rows, 5.0, 10.0)[0] == start


def test_an_end_is_not_extended_over_a_question_in_guillemets():
    rows = [(0.0, 5.0, 'لهذا السبب تركت عملي.'), (5.0, 8.0, 'كان ذلك صعبا. «متى حدث؟»'), (12.0, 16.0, 'بعد ذلك.')]
    _, end = b.sentence_bounds(rows, 0.0, 5.0, lambda lo, hi: [(6.7, 7.3), (8.0, 10.0)])
    assert end == 7.0


def test_an_end_inside_a_row_still_reaches_the_end_of_the_passage():
    rows = [(0.0, 5.0, 'That is why I left.'), (5.0, 8.0, 'It was hard. I was tired.'), (12.0, 16.0, 'Later.')]
    _, end = b.sentence_bounds(rows, 0.0, 5.0, lambda lo, hi: [(6.7, 7.3), (8.0, 10.0)])
    assert end == 8.3


def test_japanese_question_endings_are_recognised():
    rows = [(0.0, 4.0, 'ゲーム業界に来た'), (4.0, 6.0, 'という事でございます'), (6.4, 8.0, '最も影響を与えた監督は誰だと思いますか')]
    _, end = b.sentence_bounds(rows, 0.0, 8.0)
    assert end <= 6.4  # ends on 「ございます」, before the next question


def test_start_moves_back_to_the_beginning_of_its_sentence():
    start, _ = b.sentence_bounds(ROWS, 108.0, 112.0)  # pipeline started on "figure out exactly…"
    assert start == 104.0


def test_a_dangling_opener_is_not_left_at_the_end():
    _, end = b.sentence_bounds(ROWS, 112.0, 124.0)  # ended on "It seems like"
    assert end >= 128.0


def test_pauses_end_sentences_when_asr_has_no_punctuation():
    rows = [(10.0, 12.0, 'ゲーム業界に来た'), (12.0, 13.0, 'という事でございます'), (14.2, 16.0, '次の質問です'), (16.0, 18.0, 'どう思いますか')]
    assert b.sentence_bounds(rows, 10.0, 12.0) == (10.0, 13.4)  # finishes the phrase, stops at the 1.2 s pause


def test_extension_is_bounded():
    rows = [(float(i), float(i + 1), f'word {i} and') for i in range(0, 200)]  # never a sentence end
    start, end = b.sentence_bounds(rows, 50.0, 60.0)
    assert end - 60.0 <= b.MAX_TAIL_SEC + 1 and 50.0 - start <= b.MAX_LEAD_SEC + 1


def test_model_can_finish_the_answer_but_not_pick_another_clip():
    finish = lambda *_: {'start_line': 1, 'end_line': 6}      # window ids: row 0 is id 0
    assert b.refine_with_model(ROWS, 104.0, 116.0, finish) == (104.0, 128.4)
    wander = lambda *_: {'start_line': 6, 'end_line': 6}      # a single unrelated row
    assert b.refine_with_model(ROWS, 104.0, 124.0, wander) is None
    broken = lambda *_: {'start_line': 'x'}
    assert b.refine_with_model(ROWS, 104.0, 116.0, broken) is None


def test_refine_clips_falls_back_to_sentence_bounds_when_the_model_fails():
    def boom(*_):
        raise RuntimeError('provider down')
    assert b.refine_clips(ROWS, [(104.0, 116.0)], boom) == [b.sentence_bounds(ROWS, 104.0, 116.0)]
    assert b.refine_clips(ROWS, [(104.0, 116.0)], None) == [b.sentence_bounds(ROWS, 104.0, 116.0)]


def test_end_snaps_into_the_real_pause_instead_of_the_estimate():
    # "…responsible." really ends at 6.1 s; the row estimate says 6.9 s, 0.4 s into "It seems like".
    rows = [(0.0, 4.0, 'We have thought carefully about this.'),
            (4.0, 8.0, "That's what I mean when I say we're responsible. It seems like"),
            (9.0, 13.0, 'we have different definitions of a genius.')]
    pauses = lambda lo, hi: [(6.1, 6.5)]
    _, end = b.sentence_bounds(rows, 0.0, 8.0, pauses)
    assert 6.1 < end <= 6.35  # inside the pause, before the next sentence starts at 6.5


def test_an_end_without_a_pause_finishes_the_next_sentence_that_has_a_breath():
    # "…is here." runs straight into "Second point…": no pause there, so end after the next breath.
    rows = [(0.0, 5.0, 'First point is here.'), (5.0, 10.0, 'Second point follows.'), (10.0, 14.0, 'And the conclusion.')]
    pauses = lambda lo, hi: [(7.0, 7.2), (10.0, 10.9)]  # a hitch mid-sentence, then a clear breath
    _, end = b.sentence_bounds(rows, 0.0, 5.0, pauses)
    assert 10.0 < end < 10.9


def test_a_pause_after_the_rest_of_the_row_is_not_taken_for_the_sentence_end():
    # Demo 02: "…responsible." pauses at 3230.07; the pause at 3231.5 comes after "It seems like".
    rows = [(3226.94, 3231.46, "balance. That's what I mean when I say that we're being responsible. It seems like"),
            (3232.42, 3236.12, 'it is possible that we just have different definitions.')]
    pauses = lambda lo, hi: [(3230.07, 3230.47), (3231.5, 3231.84)]
    _, end = b.sentence_bounds(rows, 3226.94, 3231.46, pauses)
    assert 3230.07 < end < 3230.47


def test_a_long_pause_just_after_extends_to_finish_the_passage():
    rows = [(0.0, 4.0, 'The more you do, the more they attack you.'), (4.0, 6.0, 'State of the world. It will just escalate'),
            (10.0, 13.0, 'One thing I noticed about ideas.')]
    pauses = lambda lo, hi: [(4.9, 5.2), (6.1, 9.9)]  # after "world.", then the passage ends
    _, end = b.sentence_bounds(rows, 0.0, 5.0, pauses)
    assert 6.1 < end < 6.5


def test_start_begins_after_the_pause_before_the_first_word():
    rows = [(0.0, 4.0, 'Previous topic ends here.'), (4.0, 8.0, 'New question starts now.'), (8.0, 12.0, 'And it goes on.')]
    start, _ = b.sentence_bounds(rows, 4.0, 12.0, lambda lo, hi: [(3.6, 4.3)])
    assert 4.1 <= start < 4.3


def test_real_silence_detection_finds_the_pause(tmp_path):
    import subprocess
    wav = tmp_path / 'speech.wav'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=300:d=2', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono:d=0.8',
                    '-f', 'lavfi', '-i', 'sine=f=300:d=2', '-filter_complex', '[0][1][2]concat=n=3:v=0:a=1', '-y', str(wav)], check=True)
    gaps = b.audio_silences(wav)(0, 4.8)
    assert any(1.9 < s < 2.1 and 2.7 < e < 2.9 for s, e in gaps)



def test_speaker_turn_prevents_extending_a_finished_answer_into_the_next_question():
    rows = [(0., 5., '>> We tried a lot of things'), (5., 10., 'and now we have one clear focus'),
            (10.01, 14., '>> Looking at the leadership changes last year.'),
            (14.01, 18., 'You changed responsibilities. Will this continue'),
            (18.01, 22., 'or is this temporary?'), (22.01, 26., '>> It is going well.')]
    assert b.sentence_bounds(rows, 0., 10.)[1] <= 10.01
    assert b.sentence_bounds(rows, 0., 16.)[1] <= 10.01


def test_a_new_speaker_statement_is_not_discarded_as_a_question():
    rows = [(0., 6., '>> This is the first point.'), (6.01, 12., '>> I agree and here is another point.')]
    assert b.sentence_bounds(rows, 0., 12.)[1] >= 12.


def test_audio_pause_search_cannot_extend_across_the_next_speaker_turn():
    rows = [(0., 5., '>> This is our answer.'), (5.01, 9., '>> Next question introduction.'),
            (9.01, 13., 'What happens next?')]
    pauses = lambda *_: [(9., 9.9)]
    assert b.sentence_bounds(rows, 0., 5., pauses)[1] <= 5.01


# RC156 Win QA #7: two neighbouring clips were both "finished" into one identical 0-57.8s span.
SENTENCES = [(float(t), float(t + 2), f'Sentence {t}.') for t in range(0, 60, 2)]


def merge_everything(_prompt, payload):
    return {'start_line': 0, 'end_line': len(payload['lines']) - 1}


def test_model_refinement_cannot_merge_neighbouring_clips():
    clips = [(0.0, 28.0), (30.0, 58.0)]
    # Each clip alone accepts the merged span: this is what produced the duplicate drafts.
    assert b.refine_with_model(SENTENCES, *clips[0], merge_everything) == b.refine_with_model(SENTENCES, *clips[1], merge_everything)
    (a_start, a_end), (b_start, b_end) = b.refine_clips(SENTENCES, clips, merge_everything)
    assert a_end <= b_start
    assert [(a_start, a_end), (b_start, b_end)] == [b.sentence_bounds(SENTENCES, *clip) for clip in clips]


def test_model_refinement_inside_the_gap_is_kept_and_order_does_not_matter():
    clips = [(30.0, 40.0), (0.0, 10.0)]  # unsorted on purpose

    def finish_to_gap(_prompt, payload):
        texts = [line['text'] for line in payload['lines']]
        if payload['start_line'] == texts.index('Sentence 0.'):
            return {'start_line': payload['start_line'], 'end_line': texts.index('Sentence 26.')}
        return {'start_line': payload['start_line'], 'end_line': payload['end_line']}

    refined = b.refine_clips(SENTENCES, clips, finish_to_gap)
    assert refined[1] == b.sentence_bounds(SENTENCES, 0.0, 28.0)
    assert refined[1][1] <= 30.0
    assert b.neighbor_limits(clips) == [(10.0, float('inf')), (float('-inf'), 30.0)]


def test_leading_residual_tail_before_pause_valley_is_trimmed():
    # Real interview cold-open defect (Deng Yu / Yao Shunyu): prior sentence's final syllable
    # bleeds 0.12-0.39s past row start 10.0s, followed by a 0.63s silence valley (10.39, 11.02)
    # before the clip's actual first word at 11.02s.
    rows = [(6.0, 10.0, '上一段话题讲到这里。'),
            (10.0, 13.5, '你好像很喜欢住在河边海边。'),
            (13.6, 17.0, '包括你在芝加哥住的也离水很近。')]
    pauses = lambda lo, hi: [(10.39, 11.02)]
    start, _ = b.sentence_bounds(rows, 10.0, 17.0, pauses)
    assert 10.90 <= start <= 11.02


def test_trailing_bare_conjunction_stub_after_pause_is_dropped():
    # Real Yao Shunyu tail defect: unpunctuated ASR clip finishes "一下打到 80 多" at 44.44s,
    # pauses (44.44, 44.70), and leaks the next sentence's first connector "所以" (44.70-45.16s).
    rows = [(34.0, 39.1, '然后 Claude 4.6 变成 60 多了'),
            (39.5, 44.44, '然后 Gemini 3 Deep Think 一下打到 80 多'),
            (44.70, 45.16, '所以')]
    pauses = lambda lo, hi: [(44.44, 44.70)]
    _, end = b.sentence_bounds(rows, 34.0, 45.16, pauses)
    assert 44.44 <= end < 44.70


def test_trailing_unfinished_host_prompt_without_question_mark_is_dropped():
    # Real Deng Yu tail defect: unpunctuated ASR clip finishes guest answer at 40.72s, pauses 0.84s,
    # and catches the first half of the host's next prompt ("可能你那时候还是个什么样的") with no '?' yet.
    rows = [(35.8, 37.76, '水是你重要灵感的诞生地'),
            (37.76, 40.72, '可能我觉得真的是对水有一种亲近感'),
            (41.56, 43.04, '可能你那时候还是个什么样的')]
    pauses = lambda lo, hi: [(40.72, 41.56)]
    _, end = b.sentence_bounds(rows, 35.8, 43.04, pauses)
    assert 40.72 <= end < 41.56


def test_cold_open_causal_conclusion_absorbs_preceding_topic_anchor_within_limits():
    # Real Yao Shunyu cold-open defect: clip picked on "所以现在大家都打到 80 多..." without the
    # immediately preceding sentence naming ARC-AGI. Absorb the premise row unless a neighbour blocks it.
    rows = [(10.0, 14.2, '最近 ARC-AGI 这个推理基准大家都在刷。'),
            (14.8, 18.2, '所以现在大家都打到 80 多，幸亏没有人超过 83。'),
            (18.5, 23.0, '因为超过 83 的题目很多本身是不良好定义的。')]
    start, _ = b.sentence_bounds(rows, 14.8, 23.0)
    assert start == 10.0
    # When an earlier selected clip already owns [0.0, 14.2], refine_clips must NOT cross into it.
    clips = [(0.0, 14.2), (14.8, 23.0)]
    refined = b.refine_clips([(0.0, 10.0, '前面一段完整内容。'), *rows], clips)
    assert refined[0][1] <= refined[1][0]
    assert refined[1][0] >= 14.2


def test_unpunctuated_chinese_two_row_trailing_question_is_rolled_back():
    rows = [
        (0.0, 12.5, '潮水对我来说比较像是提醒我无常的恒常性'),
        (12.5, 27.6, '就是潮来潮往它的那个往复其实是恒常的'),
        (27.6, 35.44, '没有什么就永远不变的但也没有什么需要绝望那下一刻也要来了'),
        (35.44, 36.68, '那个是哪一年'),
        (36.68, 38.00, '开始写这个剧'),
    ]
    _, end = b.sentence_bounds(rows, 0.0, 38.0)
    assert 35.4 <= end <= 35.85


def test_compound_two_sentence_english_host_question_rolls_back_before_first_sentence():
    rows = [
        (0.0, 17.5, 'There is a very strong power law in enterprise AI adoption.'),
        (17.5, 28.8, 'I think Stripe is spending 1% while the average corporation is spending 0.1%.'),
        (28.8, 36.32, 'digit, you know, increasing on tokens. Do you expect the power law to remain in that a lot of'),
        (36.32, 42.0, 'the business model is going to be driven by these sort of super empowered builders. Do you expect'),
        (42.0, 44.0, 'it to become more diffused?'),
    ]
    _, end = b.sentence_bounds(rows, 0.0, 44.0)
    assert 31.0 <= end <= 33.0


def test_unanswered_topic_pivot_and_dangling_eof_clause_roll_back_to_closed_sentence():
    pivot_rows = [
        (0.0, 16.0, 'Mexico spends 2.5% of GDP on healthcare and they are working on an AI doctor now.'),
        (16.0, 30.12, 'And that is like a miracle. It totally is a miracle.'),
        (30.12, 36.04, 'Another version of this for the US is, I think a fundamental sales pitch from the AI industry'),
        (36.04, 42.04, 'has been something like we will give you material wealth in exchange for your freedom and agency.'),
    ]
    _, pivot_end = b.sentence_bounds(pivot_rows, 0.0, 42.04)
    assert 30.1 <= pivot_end <= 30.55

    dangling_rows = [
        (0.0, 38.4, 'All of US federal government revenue will be consumed by entitlement spending.'),
        (38.4, 49.12, 'All of federal government revenue that goes to Washington will just be used to pay'),
        (49.12, 55.0, "interest on the debt and entitlements. A country can't just spend all of its money on entitlements"),
        (55.0, 55.98, 'and interest and it...'),
    ]
    _, dang_end = b.sentence_bounds(dangling_rows, 0.0, 55.98)
    assert 51.0 <= dang_end <= 52.8


def test_bgm_adaptive_audio_silences_finds_speech_pause_over_minus_25db_bed(tmp_path):
    import subprocess
    wav = tmp_path / 'speech_over_bgm.wav'
    # Continuous -24dB background tone (loud enough to defeat -32dB silencedetect) + louder speech bursts [0..1.8s] and [2.6..4.4s]
    af = "aevalsrc='0.06*sin(2*PI*220*t) + 0.35*sin(2*PI*620*t)*(between(t,0.1,1.8)+between(t,2.6,4.3))':s=16000:d=4.5"
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', af, '-y', str(wav)], check=True)
    gaps = b.audio_silences(wav, noise_db=-32, min_sec=0.3)(0.0, 4.5)
    assert any(1.70 <= s <= 1.95 and 2.50 <= e <= 2.75 for s, e in gaps)
