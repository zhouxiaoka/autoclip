import pytest

from backend.services.studio.automotion.direction import Shot, direct, graphic_for
from backend.services.studio.automotion.direction_render import frame_at
from backend.services.studio.automotion.motion_document import Window
from backend.services.studio.automotion.studio_motion import prepare_motion
from backend.services.studio.automotion.v11.engine import select_style_kit
from backend.services.studio.models import Draft, Packaging, PackagingCue, Scene
from backend.services.studio.templates.cloner import StyleBlueprint
from backend.services.studio.templates.cloner_parts.style_document import StyleDocument


@pytest.mark.parametrize(
    "line,kind,values",
    [
        ("It rose from 20% to 65%.", "change", (20, 65)),
        ("In 1999, it began.", "timeline", (1999,)),
        ("从2010年到2020年", "timeline", (2010, 2020)),
        ("It took eight weeks.", "duration", (8,)),
        ("完成了75%。", "share", (75,)),
        ("Are you buying or selling?", "fork", ()),
        ("持续了12个月", "duration", (12,)),
    ],
)
def test_shapes(line, kind, values):
    g = graphic_for(line)
    assert g.kind == kind and g.values == values


@pytest.mark.parametrize(
    "line",
    [
        "Almost 60%",
        "Over 30 days",
        "2019 dollars",
        "more than 3 years",
        "up 1.5%",
        "1 to 5 days",
        "from 20% to 50",
        "one or two",
        "It took a while",
        "about ten years",
        "12-18 months",
        "3.5 hours",
        "2020年左右",
        "I paid $2020",
        "at least 12个月",
    ],
)
def test_skip(line):
    assert graphic_for(line) is None


def build(text="It took 8 days.", portrait=False, burned=False):
    p = Packaging(
        template="podcast_en",
        audience_language="en",
        burned_captions=burned,
        cues=[PackagingCue(start=1, end=2.5, text=text)],
    )
    d = Draft(
        id="test",
        title="test",
        aspect="portrait" if portrait else "landscape",
        packaging=p,
        scenes=[Scene(id="a", start=0, end=8)],
    )
    return {
        "draft": d,
        "source_revision": "x",
        "kit": select_style_kit(),
        "style": StyleDocument.from_blueprint(StyleBlueprint()),
    }


DEFAULT_SHOTS = (Shot(0, 8, (0.45, 0.3)),)


def choose(kw, shots=DEFAULT_SHOTS):
    return direct(prepare_motion(**kw), shots=shots, **kw)


@pytest.mark.parametrize("portrait", [True, False])
@pytest.mark.parametrize(
    "text", ["10%", "In 1990", "4 hours", "从10%到90%", "Coffee vs tea", "Just speech."]
)
def test_seek(text, portrait):
    Image = pytest.importorskip("PIL.Image")
    plate = Image.new("RGB", (360, 640) if portrait else (640, 360), "#123456")
    plate.paste("#AA5500", (45, 40, 130, 250))
    result = choose(build(text, portrait))
    assert len(result.moves) == 1
    assert frame_at(result, plate, 0) is plate
    a = frame_at(result, plate, 2.5)
    assert a.tobytes() != plate.tobytes()
    assert frame_at(result, plate, result.moves[0].end) is plate
    assert a.tobytes() == frame_at(result, plate, 2.5).tobytes()


def test_avoidance():
    kw = build()
    kw["reserved"] = (Window(start_ms=1200, end_ms=3000),)
    assert not choose(kw).moves
    saved = prepare_motion(**kw)
    kw["draft"].revision += 1
    with pytest.raises(ValueError, match="fresh"):
        direct(saved, shots=(), **kw)
    assert not choose(build("Speech", burned=True)).moves
    assert not choose(build("Speech"), (Shot(0, 8),)).moves
    assert not choose(
        build("Speech"), (Shot(0, 2, (0.5, 0.5)), Shot(2, 8, (0.5, 0.5)))
    ).moves
    with pytest.raises(ValueError, match="timeline"):
        choose(build(), (Shot(0, 7), Shot(2, 8)))


def test_synonyms_do_not_imply_choices():
    assert graphic_for("Customers or clients?") is None
    assert graphic_for("Maybe like 20 years ago") is None
    assert graphic_for("I saw it like 20 years ago.") is None
    assert graphic_for("Let's say 10% per month.") is None
    assert graphic_for("We now have 2,000 members.").values == (2000,)
    assert graphic_for("We have 3,500 members.") is None
    assert graphic_for("We now have 2,000,000 users.") is None


def test_clip_word_binding():
    kw = build("We saw 25%")
    words = ((1.0, "We"), (1.15, " saw"), (1.55, " 25%"))

    def chosen(w):
        return direct(prepare_motion(**kw), shots=(), word_times={0: w}, **kw).moves

    assert chosen(words)[0].start == 1.55
    assert not chosen(words[:-1])
    assert not chosen((*words[:-1], (3.0, "25%")))


def test_unit_preservation_and_count_frame():
    Image = pytest.importorskip("PIL.Image")
    result = choose(build("We see 200 visitors per month.", True))
    assert result.moves[0].graphic.labels == ("200", "visitors per month")
    frame = Image.new("RGB", (360, 640))
    assert frame_at(result, frame, 2.8).tobytes() != frame.tobytes()


def test_camera_scan_resets_on_cut_and_rejects_groups(monkeypatch):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    from backend.services.studio.automotion.direction import scan_plate
    from backend.services.studio.framing_parts import detection

    class Source:
        def __init__(self):
            self.n = 0

        def isOpened(self):
            return True

        def get(self, key):
            return {3: 480, 4: 270, 5: 8}[key]

        def read(self):
            self.n += 1
            return True, np.full((270, 480, 3), 20 if self.n <= 24 else 200, np.uint8)

        def release(self):
            pass

    class Detector:
        def detect(self, frame):
            face = [180, 80, 100, 100]
            return None, [face] if frame[0, 0, 0] < 100 else [face, face]

    monkeypatch.setattr(cv2, "VideoCapture", lambda _: Source())
    monkeypatch.setattr(
        detection, "create_detector", lambda *args, **kwargs: Detector()
    )
    shots = scan_plate("fixture", 6)
    assert len(shots) == 2
    assert shots[0].focus is not None
    assert shots[0].end == shots[1].start == 3
    assert shots[1].focus is None
