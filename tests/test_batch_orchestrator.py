import json

from scripts.batch_orchestrator import initialize_batch, load_batch_manifest, run_batch
from scripts.douyin_list_collector import CollectedItem, CollectionResult


def sample_collection():
    return CollectionResult(
        items=[
            CollectedItem(1, "https://www.douyin.com/video/11", "11", "video"),
            CollectedItem(2, "https://www.douyin.com/note/22", "22", "note"),
        ],
        list_type="likes",
        order_basis="page_order",
        is_complete=True,
        stop_reason="limit_reached",
    )


def test_initialize_batch_writes_resumable_manifest_and_indexes(tmp_path):
    manifest = initialize_batch(
        tmp_path / "batch",
        sample_collection(),
        requested_limit=2,
        focus="提炼步骤",
    )

    stored = json.loads((tmp_path / "batch" / "batch-manifest.json").read_text(encoding="utf-8"))
    assert manifest == stored
    assert stored["schema_version"] == "1.0"
    assert stored["status"] == "queued"
    assert stored["order_basis"] == "page_order"
    assert [item["status"] for item in stored["items"]] == ["queued", "queued"]
    assert load_batch_manifest(tmp_path / "batch")["focus"] == "提炼步骤"
    assert (tmp_path / "batch" / "index.md").is_file()
    assert (tmp_path / "batch" / "index.html").is_file()


def test_run_batch_persists_each_result_and_skips_finished_items_on_resume(tmp_path):
    batch_dir = tmp_path / "batch"
    initialize_batch(batch_dir, sample_collection(), requested_limit=2, focus="")
    calls = []

    def analyze_item(item, output_root, max_visual_calls):
        calls.append((item["source_id"], output_root, max_visual_calls))
        package = output_root / f"douyin_{item['source_id']}"
        package.mkdir(parents=True)
        return {
            "returncode": 0,
            "status": "partial" if item["source_id"] == "11" else "completed",
            "package_dir": str(package),
            "visual_calls_used": 2,
        }

    first = run_batch(batch_dir, analyze_item, max_total_visual_calls=10, continue_on_error=True)
    second = run_batch(batch_dir, analyze_item, max_total_visual_calls=10, continue_on_error=True)

    assert first["status"] == "partial"
    assert second["status"] == "partial"
    assert [call[0] for call in calls] == ["11", "22"]
    assert calls[0][2] == 10
    assert calls[1][2] == 8
    assert [item["status"] for item in second["items"]] == ["partial", "completed"]
    assert second["visual_calls_used"] == 4


def test_run_batch_records_failure_and_continues(tmp_path):
    batch_dir = tmp_path / "batch"
    initialize_batch(batch_dir, sample_collection(), requested_limit=2, focus="")

    def analyze_item(item, output_root, max_visual_calls):
        del output_root, max_visual_calls
        if item["source_id"] == "11":
            return {
                "returncode": 2,
                "status": "failed",
                "error": "AUTHENTICATION_REQUIRED",
                "message": "login required",
                "visual_calls_used": 0,
            }
        return {
            "returncode": 0,
            "status": "completed",
            "package_dir": str(batch_dir / "items" / "douyin_22"),
            "visual_calls_used": 1,
        }

    manifest = run_batch(batch_dir, analyze_item, max_total_visual_calls=3, continue_on_error=True)

    assert manifest["status"] == "partial"
    assert manifest["items"][0]["status"] == "needs_user_action"
    assert manifest["items"][0]["error"] == "AUTHENTICATION_REQUIRED"
    assert manifest["items"][1]["status"] == "completed"


def test_run_batch_stops_before_exceeding_global_visual_budget(tmp_path):
    batch_dir = tmp_path / "batch"
    initialize_batch(batch_dir, sample_collection(), requested_limit=2, focus="")
    calls = []

    def analyze_item(item, output_root, max_visual_calls):
        del output_root
        calls.append((item["source_id"], max_visual_calls))
        return {
            "returncode": 0,
            "status": "completed",
            "package_dir": str(batch_dir / "items" / item["source_id"]),
            "visual_calls_used": max_visual_calls,
        }

    manifest = run_batch(batch_dir, analyze_item, max_total_visual_calls=1, continue_on_error=True)

    assert calls == [("11", 1)]
    assert manifest["items"][1]["status"] == "failed"
    assert manifest["items"][1]["error"] == "BATCH_BUDGET_EXHAUSTED"
