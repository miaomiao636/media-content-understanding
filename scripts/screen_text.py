"""Bounded local video OCR. Screen text is evidence, never speech transcription."""
import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path


def sample_times(duration, limit=240):
    if not math.isfinite(duration) or duration <= 0 or limit < 1:
        raise ValueError("duration 和 limit 必须为正数")
    count = min(math.ceil(duration), min(limit, 1200))
    return [round(i * duration / count, 3) for i in range(count)]


def merge_rows(rows):
    merged = []
    for row in rows:
        if (merged and row["text"] and row["text"] == merged[-1]["text"]
                and row["start"] == merged[-1]["end"]):
            merged[-1]["end"] = row["end"]
        else:
            merged.append(dict(row))
    return merged


def extract(media, output, duration, limit=240):
    media = media.expanduser().resolve()
    if not media.is_file():
        raise ValueError("本地媒体文件不存在")
    times = sample_times(duration, limit)
    output.mkdir(parents=True, exist_ok=True)
    frames = output / "frames"
    frames.mkdir(exist_ok=True)
    backend = "unavailable"
    engine = None
    if sys.platform == "darwin" and shutil.which("swift"):
        engine = ["swift", str(Path(__file__).with_name("screen_text.swift"))]
        backend = "apple-vision"
    elif shutil.which("tesseract"):
        engine = ["tesseract"]
        backend = "tesseract"
    rows, failures = [], []
    for index, moment in enumerate(times):
        frame = frames / f"{index:04d}.png"
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-ss", str(moment), "-i", str(media),
                            "-frames:v", "1", "-vf", "scale=1920:1920:force_original_aspect_ratio=decrease",
                            "-y", str(frame)], check=True,
                           capture_output=True, timeout=30)
            rows.append({"start": moment, "end": times[index + 1] if index + 1 < len(times)
                         else duration, "frame": str(frame.relative_to(output)), "text": ""})
        except (OSError, subprocess.SubprocessError):
            failures.append(index)
    recognized = 0
    if engine and rows:
        try:
            if backend == "apple-vision":
                result = subprocess.run(engine + [str(output / r["frame"]) for r in rows],
                                        capture_output=True, text=True, timeout=180, check=True)
                texts = json.loads(result.stdout)
                if not isinstance(texts, list) or len(texts) != len(rows):
                    raise ValueError("OCR result count mismatch")
                for row, text in zip(rows, texts):
                    if not isinstance(text, str):
                        raise ValueError("Invalid OCR text")
                    row["text"] = text.strip()
                recognized = len(rows)
            else:
                for row in rows:
                    result = subprocess.run(engine + [str(output / row["frame"]), "stdout",
                                                      "-l", "chi_sim+eng"],
                                            capture_output=True, text=True, timeout=30, check=True)
                    row["text"] = result.stdout.strip()
                    recognized += 1
        except (OSError, subprocess.SubprocessError, ValueError):
            failures.append("ocr")
    report = {"backend": backend, "duration": duration, "planned_frames": len(times),
              "recognized_frames": recognized, "sampling_interval": duration / len(times),
              "complete_sampling": recognized == len(times) and not failures,
              "failures": failures, "rows": merge_rows(rows)}
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    body = ["# 画面文字（OCR，非语音转写）", "", "自动识别结果，必须对照帧图复核；采样可能遗漏短暂文字。", ""]
    for row in report["rows"]:
        body.extend([f"## {row['start']:.3f}–{row['end']:.3f} 秒", "",
                     row["text"] or "未识别到文字，需查看帧图。", "",
                     f"[对应帧]({row['frame']})", ""])
    (output / "screen-text.md").write_text("\n".join(body), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="本地画面文字识别，不调用付费模型")
    parser.add_argument("media", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--max-frames", type=int, default=240)
    args = parser.parse_args()
    report = extract(args.media, args.output, args.duration, args.max_frames)
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, ensure_ascii=False))
