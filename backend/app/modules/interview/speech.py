"""Optional browser measurements. They never contribute to interview scores."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SpeechTiming(BaseModel):
    """Send aggregate timing only, without audio or intermediate transcripts."""

    model_config = ConfigDict(extra="forbid", strict=True)
    duration_ms: int = Field(gt=0, le=3_600_000, description="Recording time including pauses.")
    pause_ms: int | None = Field(default=None, ge=0, description="Total measured silence, if known.")
    recognized_word_count: int | None = Field(
        default=None, gt=0, le=4000, description="Word count before transcript edits, if available."
    )

    @model_validator(mode="after")
    def check_pauses(self):
        if self.pause_ms is not None and self.pause_ms >= self.duration_ms:
            raise ValueError("Pauses must be shorter than the recording.")
        return self


class SpeechMetrics(BaseModel):
    duration_ms: int
    pause_ms: int | None = None
    pause_percent: float | None = None
    word_count: int
    word_count_source: Literal["recognized", "submitted"]
    words_per_minute: float = Field(description="Average rate across the recording, including pauses.")
    feedback: str


def measure_speech(timing: SpeechTiming, answer: str) -> dict:
    words = timing.recognized_word_count or len(answer.split())
    rate = round(60_000 * words / timing.duration_ms, 1)
    feedback = [f"Your estimated pace was {rate:g} words per minute."]
    if timing.recognized_word_count is None:
        feedback.append("This estimate uses the submitted transcript, so edits can change it.")
    paused = timing.pause_ms
    fraction = None
    if paused is not None:
        fraction = round(100 * paused / timing.duration_ms, 1)
        feedback.append(f"Pauses took up {fraction:g}% of the recording.")
        if paused == 0:
            feedback.append("Try a short pause between your main point and your example.")
    return SpeechMetrics(
        duration_ms=timing.duration_ms,
        pause_ms=paused,
        pause_percent=fraction,
        word_count=words,
        word_count_source="recognized" if timing.recognized_word_count else "submitted",
        words_per_minute=rate,
        feedback=" ".join(feedback),
    ).model_dump(exclude_none=True)
