from scripts.screen_text import extract, merge_rows, sample_times


def test_twenty_second_music_clip_gets_temporal_coverage():
    times = sample_times(20)
    assert len(times) == 20
    assert times[0] == 0 and times[-1] == 19
    assert len(sample_times(3600)) == 240


def test_deduplication_does_not_erase_reappearing_captions():
    rows = [{"start": i, "end": i + 1, "text": text, "frame": str(i)}
            for i, text in enumerate(["字幕A", "字幕A", "", "字幕A", "字幕B"])]
    merged = merge_rows(rows)
    assert len(merged) == 4
    assert merged[0]["end"] == 2
    assert merged[2]["start"] == 3


def test_missing_ocr_backend_keeps_frames_and_reports_incomplete(tmp_path, monkeypatch):
    from types import SimpleNamespace

    media = tmp_path / "video.mp4"
    media.write_bytes(b"fixture")
    monkeypatch.setattr("scripts.screen_text.shutil.which", lambda _: None)

    def render(command, **kwargs):
        from pathlib import Path
        Path(command[-1]).write_bytes(b"frame")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("scripts.screen_text.subprocess.run", render)
    output = tmp_path / "ocr"
    report = extract(media, output, 3)
    assert report["backend"] == "unavailable"
    assert not report["complete_sampling"]
    assert len(list((output / "frames").glob("*.png"))) == 3
    assert (output / "screen-text.md").is_file()
