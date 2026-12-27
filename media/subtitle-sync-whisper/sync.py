"""Align subtitle cues using audio activity or matching words from a transcript."""

from __future__ import annotations

from dataclasses import dataclass
import re
from difflib import SequenceMatcher
from math import ceil
from statistics import median


@dataclass(frozen=True)
class Cue:
    start: float
    end: float


@dataclass(frozen=True)
class TextSegment:
    start: float
    end: float
    text: str
    words: tuple[tuple[str, float, float], ...] = ()


@dataclass(frozen=True)
class Alignment:
    offset: float
    scale: float
    confidence: float
    corrected: bool


@dataclass(frozen=True)
class TextAlignment:
    confidence: float
    matched_words: int
    total_words: int
    corrected: bool
    matched_cues: int = 0
    total_cues: int = 0


def _activity(cues: list[Cue], duration: float, step: float) -> list[int]:
    result = [0] * max(1, ceil(duration / step))
    for cue in cues:
        first = max(0, int(cue.start / step))
        last = min(len(result), ceil(cue.end / step))
        for index in range(first, last):
            result[index] = 1
    return result


def _score(reference: list[int], subtitles: list[int], offset: float, scale: float, step: float) -> float:
    overlap = reference_active = subtitle_active = 0
    for index, value in enumerate(subtitles):
        if not value:
            continue
        # The candidate transform maps subtitle time to audio time.
        source_time = index * step * scale + offset
        source_index = round(source_time / step)
        if 0 <= source_index < len(reference):
            subtitle_active += 1
            if reference[source_index]:
                overlap += 1
    reference_active = sum(reference)
    if not subtitle_active or not reference_active:
        return 0.0
    precision = overlap / subtitle_active
    recall = overlap / reference_active
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def align(
    audio_segments: list[Cue],
    subtitle_cues: list[Cue],
    duration: float,
    min_offset: float = 0.7,
    min_scale_delta: float = 0.002,
    min_confidence: float = 0.55,
) -> Alignment:
    """Find a global offset and small time-scale correction.

    Search resolution is intentionally coarse enough for CPU operation; the
    output is rounded to milliseconds and can be reviewed from the report.
    """
    step = 0.2
    reference = _activity(audio_segments, duration, step)
    subtitles = _activity(subtitle_cues, duration + 120, step)
    best = (0.0, 1.0, -1.0)
    best_distance = float("inf")
    for scale_index in range(-20, 21):
        scale = 1.0 + scale_index * 0.001
        for offset_index in range(-600, 601, 2):
            offset = offset_index * 0.1
            score = _score(reference, subtitles, offset, scale, step)
            distance = abs(offset) + abs(scale - 1.0) * 100
            if score > best[2] + 1e-9 or (abs(score - best[2]) <= 1e-9 and distance < best_distance):
                best = (offset, scale, score)
                best_distance = distance
    offset, scale, confidence = best
    corrected = confidence >= min_confidence and (
        abs(offset) >= min_offset or abs(scale - 1.0) >= min_scale_delta
    )
    return Alignment(round(offset, 3), round(scale, 6), round(confidence, 4), corrected)


def transform(cue: Cue, alignment: Alignment) -> Cue:
    start = max(0.0, cue.start * alignment.scale + alignment.offset)
    end = max(start, cue.end * alignment.scale + alignment.offset)
    return Cue(round(start, 3), round(end, 3))


def _words(text: str) -> list[str]:
    # Hearing-impaired subtitles contain non-dialogue cues such as
    # "(music)" and "[phone rings]".  They are not present in ASR output
    # and must not lower the alignment score.
    text = re.sub(r"<[^>]+>|\{[^}]+\}|\[[^]]+\]|\([^)]*\)", " ", text.lower())
    return re.findall(r"[\w]+(?:['’][\w]+)?", text, flags=re.UNICODE)


def align_text(
    audio_segments: list[TextSegment],
    subtitle_cues: list[Cue],
    subtitle_texts: list[str],
    min_confidence: float = 0.78,
    min_matched_words: int = 12,
) -> tuple[TextAlignment, list[Cue]]:
    """Align same-language subtitles to Whisper words using monotonic matching."""
    audio_words: list[tuple[str, float, float]] = []
    for segment in audio_segments:
        if segment.words:
            for word, start, end in segment.words:
                normalized = _words(word)
                if normalized:
                    audio_words.append((normalized[0], start, end))
            continue
        words = _words(segment.text)
        if not words:
            continue
        span = max(0.01, segment.end - segment.start)
        for index, word in enumerate(words):
            start = segment.start + span * index / len(words)
            end = segment.start + span * (index + 1) / len(words)
            audio_words.append((word, start, end))
    subtitle_words: list[str] = []
    cue_word_ranges: list[tuple[int, int]] = []
    for text in subtitle_texts:
        start = len(subtitle_words)
        subtitle_words.extend(_words(text))
        cue_word_ranges.append((start, len(subtitle_words)))
    if not audio_words or not subtitle_words:
        empty = TextAlignment(0.0, 0, len(subtitle_words), False)
        return empty, subtitle_cues
    # Ignore isolated one/two-letter matches when they are surrounded by
    # unrelated text.  They are usually words such as "a", "I", or ASR
    # fragments and make repeated dialogue look aligned when it is not.
    matcher = SequenceMatcher(
        None,
        subtitle_words,
        [word for word, _, _ in audio_words],
        autojunk=False,
    )
    matches: dict[int, list[tuple[float, float]]] = {}
    matched = 0
    for subtitle_index, audio_index, size in matcher.get_matching_blocks():
        if size == 0 or (size < 2 and len(subtitle_words[subtitle_index]) < 3):
            continue
        matched += size
        for offset in range(size):
            matches.setdefault(subtitle_index + offset, []).append(
                (audio_words[audio_index + offset][1], audio_words[audio_index + offset][2])
            )
    confidence = matched / len(subtitle_words)
    corrected: list[Cue] = []
    matched_cues = 0
    for cue_index, cue in enumerate(subtitle_cues):
        start_index, end_index = cue_word_ranges[cue_index]
        timings = [timing for index in range(start_index, end_index) for timing in matches.get(index, [])]
        if timings:
            start = min(item[0] for item in timings)
            end = max(item[1] for item in timings)
            # Whisper can attach the first recognised word to t=0 when the
            # recording starts with a short lead-in.  Do not move a normal
            # subtitle cue into that lead-in; keep the source cue instead.
            if start < 0.25 and cue.start > 0.75:
                corrected.append(cue)
            elif end <= start or end - start > max(30.0, (cue.end - cue.start) * 8):
                corrected.append(cue)
            else:
                corrected.append(Cue(round(max(0.0, start), 3), round(max(start, end), 3)))
                matched_cues += 1
        else:
            corrected.append(cue)
    cue_coverage = matched_cues / len(subtitle_cues) if subtitle_cues else 0.0
    result = TextAlignment(
        confidence,
        matched,
        len(subtitle_words),
        confidence >= min_confidence and matched >= min_matched_words and cue_coverage >= 0.5,
        matched_cues,
        len(subtitle_cues),
    )
    return result, corrected
