from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path

import pysubs2
from faster_whisper import WhisperModel

from sync import Cue, TextSegment, align_text

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
LOG = logging.getLogger(__name__)
VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".webm"}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".vtt"}
GENERATED_MARKERS = (".whisper", ".autosubsync", ".ffsubsync")
ALIGNMENT_VERSION = "text-v6-source-timing"
LANGUAGE_CODES = {"en", "pl", "de", "fr", "es", "it", "pt", "nl", "cs", "sk", "ru", "uk", "sv", "da", "no", "fi", "hu", "ro", "tr"}


def env_float(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def fingerprint(video: Path, subtitle: Path) -> str:
    settings = ":".join(
        [
            os.getenv("MODEL_SIZE", "small"),
            os.getenv("DEVICE", "cpu"),
            os.getenv("COMPUTE_TYPE", "int8"),
            os.getenv("MIN_OFFSET_SECONDS", "0.7"),
            os.getenv("MIN_CONFIDENCE", "0.78"),
            os.getenv("VAD_FILTER", "true"),
        ]
    )
    value = f"{ALIGNMENT_VERSION}:{video}:{video.stat().st_size}:{video.stat().st_mtime_ns}:{subtitle}:{subtitle.stat().st_size}:{subtitle.stat().st_mtime_ns}:{settings}"
    return hashlib.sha256(value.encode()).hexdigest()


def subtitle_files(video: Path) -> list[Path]:
    result = []
    for candidate in video.parent.iterdir():
        if candidate.suffix.lower() not in SUBTITLE_EXTENSIONS:
            continue
        if any(marker in candidate.stem for marker in GENERATED_MARKERS):
            continue
        if candidate.stem == video.stem or candidate.stem.startswith(video.stem + "."):
            result.append(candidate)
    return sorted(result)


def subtitle_language(subtitle: Path) -> str:
    """Return the language marker if the worker supports it."""
    return next((part for part in subtitle.stem.lower().split(".") if part in LANGUAGE_CODES), "")


def write_whisper_fallback(video: Path, subtitle: Path, segments: list[TextSegment]) -> Path:
    """Write Whisper's own timed transcript when source text cannot be aligned safely."""
    output = subtitle.with_name(f"{subtitle.stem}{os.getenv('OUTPUT_SUFFIX', '.whisper')}{subtitle.suffix}")
    generated = pysubs2.SSAFile()
    for segment in segments:
        text = segment.text.strip()
        if not text or segment.end <= segment.start:
            continue
        generated.events.append(
            pysubs2.SSAEvent(
                start=max(0, round(segment.start * 1000)),
                end=max(0, round(segment.end * 1000)),
                text=text,
            )
        )
    if not generated.events:
        raise RuntimeError(f"Whisper returned no subtitle segments for {video}")
    temporary = output.with_name(f"{output.stem}.tmp{output.suffix}")
    generated.save(str(temporary))
    temporary.replace(output)
    return output


def write_source_alignment(subtitle: Path, parsed: pysubs2.SSAFile, corrected_cues: list[Cue]) -> Path:
    """Preserve the original text and update only the cue times."""
    output = subtitle.with_name(f"{subtitle.stem}{os.getenv('OUTPUT_SUFFIX', '.whisper')}{subtitle.suffix}")
    for event, corrected in zip(parsed.events, corrected_cues):
        event.start = int(corrected.start * 1000)
        event.end = int(corrected.end * 1000)
    temporary = output.with_name(f"{output.stem}.tmp{output.suffix}")
    parsed.save(str(temporary))
    temporary.replace(output)
    return output


def extract_audio(video: Path) -> Path:
    """Extract the audio as a 16 kHz WAV file for Whisper."""
    audio_path = Path(tempfile.gettempdir()) / f"subtitle-sync-{hashlib.sha256(str(video).encode()).hexdigest()[:16]}.wav"
    if not audio_path.exists():
        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", str(audio_path)],
            check=True,
        )
    return audio_path


def process(video: Path, subtitle: Path, model: WhisperModel, state: dict, report_dir: Path, audio_cache: dict) -> None:
    key = str(subtitle)
    current = fingerprint(video, subtitle)
    if state.get(key) == current:
        return
    LOG.info("Analyzing %s", subtitle)
    parsed = pysubs2.load(str(subtitle))
    cues = [Cue(event.start / 1000, event.end / 1000) for event in parsed.events]
    if not cues:
        state[key] = current
        return
    subtitle_lang = subtitle_language(subtitle)
    video_key = f"{video}:{video.stat().st_size}:{video.stat().st_mtime_ns}:{subtitle_lang}"
    if video_key not in audio_cache:
        audio_path = extract_audio(video)
        segments, info = model.transcribe(
            str(audio_path),
            language=subtitle_lang or None,
            vad_filter=os.getenv("VAD_FILTER", "true").lower() == "true",
            beam_size=5,
            condition_on_previous_text=False,
            temperature=0.0,
            word_timestamps=True,
        )
        segments = list(segments)
        audio_cache[video_key] = (
            [
                TextSegment(
                    segment.start,
                    segment.end,
                    segment.text,
                    tuple((word.word, word.start, word.end) for word in (segment.words or []) if word.start is not None and word.end is not None),
                )
                for segment in segments
                if segment.end > segment.start
            ],
            float(info.duration or 0),
            str(info.language or ""),
        )
    audio_segments, audio_duration, audio_language = audio_cache[video_key]
    duration = max(audio_duration, max((cue.end for cue in cues), default=0))
    if subtitle_lang != audio_language.lower():
        report = {"video": str(video), "subtitle": str(subtitle), "method": "text-alignment-skipped", "audio_language": audio_language, "subtitle_language": subtitle_lang, "confidence": 0.0, "corrected": False, "reason": "subtitle and audio languages differ"}
        report_path = report_dir / (subtitle.name + ".json")
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        LOG.info("No safe correction for %s (audio=%s subtitle=%s; languages differ)", subtitle, audio_language, subtitle_language)
        state[key] = current
        return
    text_result, corrected_cues = align_text(
        audio_segments,
        cues,
        [event.text for event in parsed.events],
        min_confidence=env_float("MIN_CONFIDENCE", 0.78),
    )
    report = {"video": str(video), "subtitle": str(subtitle), "method": "text-alignment", "audio_language": audio_language, "subtitle_language": subtitle_lang, "matched_words": text_result.matched_words, "total_words": text_result.total_words, "matched_cues": text_result.matched_cues, "total_cues": text_result.total_cues, "confidence": text_result.confidence, "corrected": text_result.corrected}
    report_path = report_dir / (subtitle.name + ".json")
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if text_result.corrected or text_result.confidence >= env_float("MIN_SOURCE_ALIGNMENT", 0.55):
        output = write_source_alignment(subtitle, parsed, corrected_cues)
        report["method"] = "text-alignment" if text_result.corrected else "text-alignment-accepted-low-confidence"
        report["corrected"] = True
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        LOG.info("Created %s with source text (matched_words=%s/%s confidence=%s)", output, text_result.matched_words, text_result.total_words, text_result.confidence)
    else:
        if os.getenv("GENERATE_FALLBACK", "true").lower() == "true":
            output = write_whisper_fallback(video, subtitle, audio_segments)
            report["method"] = "whisper-transcription-fallback"
            report["fallback_output"] = str(output)
            report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            LOG.info("Created Whisper transcript %s (source alignment rejected: confidence=%s matched_words=%s/%s)", output, text_result.confidence, text_result.matched_words, text_result.total_words)
        else:
            LOG.info("No safe correction for %s (confidence=%s matched_words=%s/%s)", subtitle, text_result.confidence, text_result.matched_words, text_result.total_words)
    state[key] = current


def main() -> None:
    roots = [Path(item) for item in os.getenv("MEDIA_ROOTS", "/movies,/tv").split(",") if item]
    state_dir = Path(os.getenv("STATE_DIR", "/state"))
    report_dir = Path(os.getenv("REPORT_DIR", "/reports"))
    state_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    model = WhisperModel(
        os.getenv("MODEL_SIZE", "small"),
        device=os.getenv("DEVICE", "cpu"),
        compute_type=os.getenv("COMPUTE_TYPE", "int8"),
        cpu_threads=int(os.getenv("CPU_THREADS", "4")),
    )
    audio_cache = {}
    target_subtitle = os.getenv("TARGET_SUBTITLE", "")
    while True:
        for root in roots:
            for video in root.rglob("*"):
                if video.is_file() and video.suffix.lower() in VIDEO_EXTENSIONS:
                    for subtitle in subtitle_files(video):
                        if target_subtitle and target_subtitle not in str(subtitle):
                            continue
                        try:
                            process(video, subtitle, model, state, report_dir, audio_cache)
                            state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                        except Exception:
                            LOG.exception("Failed to process %s", subtitle)
        time.sleep(int(os.getenv("POLL_SECONDS", "600")))


if __name__ == "__main__":
    main()
