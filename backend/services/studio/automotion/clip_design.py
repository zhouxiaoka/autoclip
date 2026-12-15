"""Multimodal brief and bounded motion design for one selected clip."""

import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from backend.services.studio.automotion.choreography import Schema, Time, Unit
from backend.services.studio.automotion.clip_art import ArtPass
from backend.services.studio.automotion.clip_camera import Shot, validate_shots

Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Face = Literal["sans", "condensed", "serif"]
Delay = Annotated[float, Field(ge=0, le=1.5)]
Shift = Annotated[float, Field(ge=-120, le=120)]


class Cue(Schema):
    start: Time
    end: Time
    text: str = Field(min_length=1, max_length=500, pattern=r"^[^\r\n]+$")


class TypeLayer(Schema):
    text: str = Field(min_length=1, max_length=32, pattern=r"^[^\r\n]+$")
    x: Unit
    y: Unit
    size: int = Field(ge=28, le=165)
    font: Face
    color: Color
    delay: Delay
    dx: Shift
    dy: Shift


class Stroke(Schema):
    points: list[tuple[Unit, Unit]] = Field(min_length=2, max_length=18)
    target: list[tuple[Unit, Unit]] | None = Field(
        default=None, min_length=2, max_length=18
    )
    fill: bool = False
    width: int = Field(ge=1, le=12)
    color: Color
    delay: Delay

    @model_validator(mode="after")
    def valid_shape(self):
        if self.target and len(self.target) != len(self.points):
            raise ValueError("Motion paths need matching vertices")
        if self.fill and len(self.points) < 3:
            raise ValueError("A filled shape requires a polygon")
        return self


class Scene(Schema):
    start: Time
    end: Time
    reason: str = Field(max_length=800)
    zone: Literal["top", "bottom", "frame", "source"]
    layers: list[TypeLayer] = Field(min_length=1, max_length=6)
    paths: list[Stroke] = Field(default_factory=list, max_length=10)


class Design(Schema):
    art: ArtPass | None = None
    title: list[Annotated[str, Field(max_length=28)]] = Field(
        min_length=1, max_length=2
    )
    deck: str = Field(max_length=80)
    rationale: str = Field(max_length=1500)
    framing: Literal["portrait", "wide"]
    center: Unit
    ink: Color
    accent: Color
    caption_font: Face
    shots: list[Shot] = Field(default_factory=list, max_length=48)
    scenes: list[Scene] = Field(max_length=5)


def check_timeline(items, duration):
    last = 0
    for item in items:
        if item.start < last or item.end <= item.start or item.end > duration + 0.001:
            raise ValueError("Invalid or overlapping time span")
        last = item.end


def validate_design(raw, cues, duration):
    plan = Design.model_validate(raw)
    validate_shots(plan.shots, duration)
    check_timeline(plan.scenes, duration)

    def numbers(text):
        return set(re.findall(r"\d+(?:[.,]\d+)*", text))

    for scene in plan.scenes:
        if not 2.499 <= scene.end - scene.start <= 7.001:
            raise ValueError("Invalid scene length")
        if scene.zone == "source":
            active = [
                shot
                for shot, end in zip(
                    plan.shots, [s.start for s in plan.shots[1:]] + [duration]
                )
                if shot.start <= scene.start and scene.end <= end
            ]
            if not active or active[0].secondary:
                raise ValueError("Source graphics need one continuous single-view shot")
        speech = " ".join(
            c.text for c in cues if c.end > scene.start and c.start < scene.end
        )
        if any(numbers(layer.text) - numbers(speech) for layer in scene.layers):
            raise ValueError("Unsupported scene number")
    if plan.art is not None:
        plan.art.check(plan.scenes, cues)
    return plan
