import argparse
import json
import subprocess

from scripts.douyin_list_collector import CollectedItem, CollectionResult
from scripts.mcu import (
    _analysis_runner,
    analyze_list,
    apply_analyze_overrides,
    build_parser,
    collect_list,
)


def collection_result():
    return CollectionResult(
        items=[CollectedItem(1, "https://www.douyin.com/video/123", "123", "video")],
        list_type="likes",
        order_basis="page_order",
        is_complete=True,
        stop_reason="limit_reached",
    )


def list_config(tmp_path):
    return {
        "paths": {"output_root": str(tmp_path / "output")},
        "acquisition": {"browser_profile_dir": str(tmp_path / "profile"), "browser_headless": False},
        "collection": {
            "default_limit": 20,
            "max_limit": 100,
            "max_scrolls": 50,
            "no_growth_rounds": 3,
            "scroll_wait_ms": 1200,
            "timeout_seconds": 120,
        },
        "batch": {"continue_on_error": True, "max_total_visual_calls": 100},
        "vision": {"max_visual_calls": 20},
    }


def test_parser_exposes_collect_and_analyze_list_commands():
    parser = build_parser()

    collect = parser.parse_args(
        ["collect-list", "--platform", "douyin", "--list-type", "likes", "--limit", "20"]
    )
    analyze = parser.parse_args(
        [
            "analyze-list",
            "--platform",
            "douyin",
            "--list-type",
            "favorites",
            "--limit",
            "20",
            "--background-only",
            "--dry-run",
        ]
    )

    assert collect.func is collect_list
    assert collect.list_type == "likes"
    assert analyze.func is analyze_list
    assert analyze.background_only is True
    assert analyze.dry_run is True


def test_collect_list_writes_portable_manifest_without_page_content(monkeypatch, tmp_path, capsys):
    config = list_config(tmp_path)
    monkeypatch.setattr("scripts.mcu.load_config", lambda path: (config, None))
    monkeypatch.setattr("scripts.mcu.collect_douyin_list", lambda args, loaded: collection_result())
    output = tmp_path / "links.json"
    args = argparse.Namespace(
        config=None,
        platform="douyin",
        list_type="likes",
        limit=1,
        output=str(output),
        background_only=True,
        require_count=False,
    )

    exit_code = collect_list(args)
    response = json.loads(capsys.readouterr().out)
    stored = json.loads(output.read_text(encoding="utf-8"))

    assert exit_code == 0
    assert response["item_count"] == 1
    assert response["output"] == str(output.resolve())
    assert stored["package_type"] == "douyin-list-collection"
    assert stored["items"][0]["canonical_url"] == "https://www.douyin.com/video/123"
    assert "page_content" not in json.dumps(stored)


def test_analyze_list_dry_run_collects_without_creating_batch(monkeypatch, tmp_path, capsys):
    config = list_config(tmp_path)
    monkeypatch.setattr("scripts.mcu.load_config", lambda path: (config, None))
    monkeypatch.setattr("scripts.mcu.collect_douyin_list", lambda args, loaded: collection_result())
    monkeypatch.setattr(
        "scripts.mcu.initialize_batch", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError())
    )
    args = argparse.Namespace(
        config=None,
        platform="douyin",
        list_type="likes",
        limit=1,
        output_root=str(tmp_path / "output"),
        batch_dir=None,
        resume=None,
        focus="",
        background_only=True,
        dry_run=True,
        require_count=False,
        continue_on_error=None,
        max_total_visual_calls=None,
        asr=None,
        asr_model=None,
        language=None,
        vision="auto",
        storyboard_interval=None,
        max_frames=None,
    )

    exit_code = analyze_list(args)
    response = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert response == {
        "ok": True,
        "dry_run": True,
        "platform": "douyin",
        "list_type": "likes",
        "requested_limit": 1,
        "item_count": 1,
        "collection_complete": True,
        "stop_reason": "limit_reached",
    }
    assert not (tmp_path / "output").exists()


def test_apply_analyze_overrides_forces_headless_and_caps_visual_calls():
    config = {
        "acquisition": {"browser_headless": False},
        "vision": {"max_visual_calls": 20},
    }
    args = argparse.Namespace(background_only=True, max_visual_calls=7)

    apply_analyze_overrides(config, args)

    assert config["acquisition"]["browser_headless"] is True
    assert config["vision"]["max_visual_calls"] == 7


def test_analysis_runner_caps_each_item_by_item_and_remaining_budget(monkeypatch, tmp_path):
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=json.dumps(
                {
                    "status": "completed",
                    "package_dir": str(tmp_path / "items" / "package"),
                    "visual_call_budget": {"used": 0},
                }
            ),
            stderr="",
        )

    monkeypatch.setattr("scripts.mcu.subprocess.run", fake_run)
    args = argparse.Namespace(
        vision="auto",
        focus="",
        asr=None,
        asr_model=None,
        language=None,
        storyboard_interval=None,
        max_frames=None,
        background_only=True,
    )
    runner = _analysis_runner(args, None, per_item_visual_calls=7)

    runner({"canonical_url": "https://www.douyin.com/video/123"}, tmp_path / "items", 30)
    runner({"canonical_url": "https://www.douyin.com/video/456"}, tmp_path / "items", 3)

    first_limit = commands[0][commands[0].index("--max-visual-calls") + 1]
    second_limit = commands[1][commands[1].index("--max-visual-calls") + 1]
    assert first_limit == "7"
    assert second_limit == "3"


def test_analyze_list_resume_reuses_saved_focus(monkeypatch, tmp_path, capsys):
    config = list_config(tmp_path)
    batch_dir = tmp_path / "batch"
    batch_dir.mkdir()
    saved_manifest = {
        "package_type": "media-analysis-batch",
        "focus": "保留原批次关注点",
        "status": "completed",
        "items": [],
    }
    monkeypatch.setattr("scripts.mcu.load_config", lambda path: (config, None))
    monkeypatch.setattr("scripts.mcu.load_batch_manifest", lambda path: saved_manifest)
    captured = {}

    def fake_runner(args, config_path, **kwargs):
        captured["focus"] = args.focus
        return lambda item, output_root, max_calls: {}

    monkeypatch.setattr("scripts.mcu._analysis_runner", fake_runner)
    monkeypatch.setattr("scripts.mcu.run_batch", lambda *args, **kwargs: saved_manifest)
    args = argparse.Namespace(
        config=None,
        resume=str(batch_dir),
        dry_run=False,
        focus="",
        continue_on_error=None,
        max_total_visual_calls=None,
        vision="auto",
        background_only=True,
    )

    exit_code = analyze_list(args)
    capsys.readouterr()

    assert exit_code == 0
    assert captured["focus"] == "保留原批次关注点"


def test_analyze_list_rejects_dry_run_resume_combination(monkeypatch, tmp_path, capsys):
    config = list_config(tmp_path)
    monkeypatch.setattr("scripts.mcu.load_config", lambda path: (config, None))
    args = argparse.Namespace(config=None, resume=str(tmp_path / "batch"), dry_run=True)

    exit_code = analyze_list(args)
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 2
    assert payload["error"] == "INVALID_COLLECTION_REQUEST"
    assert "--dry-run" in payload["message"]
