import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import pytest

from scripts import mcu
from scripts.batch_orchestrator import load_batch_manifest, run_batch
from scripts.package_naming import create_package_dir, folder_title, rename_package


def make_package(root):
    root.mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({
        "package_type": "media-analysis-package", "status": "partial",
        "source": {"source_id": "123", "title": "原始长标题"},
    }), encoding="utf-8")
    (root / "summary.md").write_text("# 科普视频制作\n", encoding="utf-8")
    (root / "summary.html").write_text("<h1>科普视频制作</h1>", encoding="utf-8")
    (root / "media").mkdir()
    (root / "media" / "frame.png").write_bytes(b"frame")
    return root


@pytest.mark.parametrize(("raw", "expected"), [
    ("Codex 长任务记忆机制 #AI #教程 https://example.com", "Codex 长任务记忆机制"),
    ("#AI教程 Codex记忆机制", "Codex记忆机制"),
    ("../A/B:C*D?E\"F<G>H|I", "A_B_C_D_E_F_G_H_I"),
    ("CON", "_CON"),
    ("LPT1.txt", "_LPT1.txt"),
    (" ... ", "待命名内容"),
    ("7683581072979226340", "待命名内容"),
])
def test_folder_title_is_readable_and_portable(raw, expected):
    assert folder_title(raw) == expected


def test_title_length_is_bounded_and_preserves_topic_words():
    assert len(folder_title("中文主题" * 50)) <= 40
    assert folder_title("anything2explainer 科普视频制作") == "anything2explainer 科普视频制作"


def test_repeated_creation_does_not_overwrite_files_or_dangling_symlinks(tmp_path):
    first = create_package_dir(tmp_path, "Codex记忆机制")
    (first / "keep").write_text("existing", encoding="utf-8")
    (tmp_path / "Codex记忆机制（2）").symlink_to(tmp_path / "missing")
    second = create_package_dir(tmp_path, "Codex记忆机制")
    assert first.name == "Codex记忆机制"
    assert second.name == "Codex记忆机制（3）"
    assert (first / "keep").read_text() == "existing"


def test_concurrent_creation_never_reuses_a_package(tmp_path):
    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(lambda _: create_package_dir(tmp_path, "同名主题"), range(8)))
    assert len(set(paths)) == 8
    assert all(path.is_dir() for path in paths)


def test_rename_preserves_source_and_relative_media_and_is_idempotent(tmp_path):
    old = make_package(tmp_path / "douyin_123_original")
    (tmp_path / "科普视频制作").mkdir()
    new = rename_package(old, "科普视频制作")
    assert new.name == "科普视频制作（2）"
    assert not old.exists()
    assert (new / "summary.html").is_file()
    assert (new / "media" / "frame.png").read_bytes() == b"frame"
    assert json.loads((new / "manifest.json").read_text())["source"]["title"] == "原始长标题"
    assert rename_package(new, "科普视频制作") == new


def batch_package(tmp_path, status="partial"):
    batch = tmp_path / "batch"
    old = make_package(batch / "items" / "douyin_123_original")
    (batch / "batch-manifest.json").write_text(json.dumps({
        "package_type": "media-analysis-batch", "status": status,
        "items": [{"source_id": "123", "status": "partial",
                   "package_dir": "items/douyin_123_original"}],
    }), encoding="utf-8")
    return batch, old


def test_rename_updates_batch_paths_and_indexes(tmp_path):
    batch, old = batch_package(tmp_path)
    new = rename_package(old, "Codex 长任务（记忆）")
    item = load_batch_manifest(batch)["items"][0]
    assert batch / item["package_dir"] == new
    assert item["source_id"] == "123"
    for index in ("index.md", "index.html"):
        content = (batch / index).read_text(encoding="utf-8")
        assert "Codex 长任务（记忆）" in content
        assert quote(item["package_dir"] + "/summary.html", safe="/") in content
        assert "douyin_123_original" not in content
    resumed = run_batch(batch, lambda *args: pytest.fail("不应重新分析已完成项"),
                        max_total_visual_calls=10, continue_on_error=True)
    assert resumed["items"][0]["package_dir"] == item["package_dir"]


def test_running_batch_is_not_renamed(tmp_path):
    _batch, old = batch_package(tmp_path, status="running")
    with pytest.raises(RuntimeError, match="运行"):
        rename_package(old, "科普视频制作")
    assert old.is_dir()


def test_rename_rolls_back_directory_when_batch_persist_fails(monkeypatch, tmp_path):
    batch, old = batch_package(tmp_path)
    before = (batch / "batch-manifest.json").read_bytes()

    def fail(*args, **kwargs):
        raise OSError("disk failure")

    monkeypatch.setattr("scripts.package_naming.atomic_write_json", fail)
    with pytest.raises(OSError):
        rename_package(old, "科普视频制作")
    assert old.is_dir()
    assert not (old.parent / "科普视频制作").exists()
    assert (batch / "batch-manifest.json").read_bytes() == before


def test_index_write_failure_restores_batch_and_package(monkeypatch, tmp_path):
    from scripts.batch_orchestrator import write_batch_indexes

    batch, old = batch_package(tmp_path)
    original = load_batch_manifest(batch)
    calls = []

    def fail_once(batch_dir, manifest):
        calls.append(manifest)
        if len(calls) == 1:
            raise OSError("index write failure")
        write_batch_indexes(batch_dir, manifest)

    monkeypatch.setattr("scripts.package_naming.write_batch_indexes", fail_once)
    with pytest.raises(OSError):
        rename_package(old, "科普视频制作")
    assert old.is_dir()
    assert load_batch_manifest(batch) == original
    assert "douyin_123_original" in (batch / "index.html").read_text(encoding="utf-8")


def test_finalize_title_is_optional_and_returns_current_path(monkeypatch, tmp_path, capsys):
    old = make_package(tmp_path / "douyin_123_original")
    monkeypatch.setattr(mcu, "finalize_package", lambda root, **kwargs: {
        "ok": False, "status": "partial", "package_dir": str(root),
        "blockers": [{"code": "SUMMARY_DRAFT"}],
    })
    assert mcu.main(["finalize", str(old)]) == 3
    assert Path(json.loads(capsys.readouterr().out)["package_dir"]) == old
    assert mcu.main(["finalize", str(old), "--title", "科普视频制作"]) == 3
    result = json.loads(capsys.readouterr().out)
    assert Path(result["package_dir"]).name == "科普视频制作"
    assert result["blockers"] == [{"code": "SUMMARY_DRAFT"}]
    assert not old.exists()
