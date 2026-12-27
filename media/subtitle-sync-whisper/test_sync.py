from sync import Cue, TextSegment, align, align_text, transform


def test_detects_constant_offset_and_corrects_cues():
    audio = [Cue(10, 12), Cue(20, 22), Cue(40, 43)]
    subtitles = [Cue(12, 14), Cue(22, 24), Cue(42, 45)]
    result = align(audio, subtitles, 60)
    assert result.corrected
    assert abs(result.offset + 2) < 0.21
    assert transform(subtitles[0], result).start < 10.2


def test_does_not_correct_when_already_aligned():
    cues = [Cue(10, 12), Cue(20, 22), Cue(40, 43)]
    result = align(cues, cues, 60)
    assert not result.corrected
    assert abs(result.offset) < 0.21


def test_text_alignment_uses_matching_whisper_words():
    audio = [TextSegment(10, 12, "Previously on McLeod's Daughters", (("Previously", 10, 10.5), ("on", 10.5, 10.7), ("McLeod's", 10.7, 11.3), ("Daughters", 11.3, 12))), TextSegment(20, 23, "The horse is outside")]
    subtitles = [Cue(1, 3), Cue(11, 14)]
    result, corrected = align_text(audio, subtitles, ["Previously on McLeod's Daughters", "The horse is outside"], min_confidence=0.9, min_matched_words=1)
    assert result.corrected
    assert result.matched_words == result.total_words
    assert corrected == [Cue(10, 12), Cue(20, 23)]
