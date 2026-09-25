"""Resumable filesystem orchestration for list-based media analysis."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict
from urllib.parse import quote

try:
    from .douyin_list_collector import CollectionResult
    from .package_tool import atomic_write_json
    from .sanitization import sanitize_error_text
except ImportError:
    from douyin_list_collector import CollectionResult
    from package_tool import atomic_write_json
    from sanitization import sanitize_error_text


BATCH_PACKAGE_TYPE = "media-analysis-batch"
FINISHED_ITEM_STATUS = {"completed", "partial"}
USER_ACTION_ERRORS = {
    "AUTHENTICATION_REQUIRED",
    "CHALLENGE_REQUIRED",
    "LIST_AUTHENTICATION_REQUIRED",
    "LIST_CHALLENGE_REQUIRED",
    "BACKGROUND_MEDIA_UNAVAILABLE",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _markdown_cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _relative_package_path(batch_dir: Path, value: str) -> str:
    package = Path(value).expanduser().resolve()
    items_root = (batch_dir / "items").resolve()
    try:
        relative = package.relative_to(items_root)
    except ValueError as exc:
        raise ValueError("分析包路径越出批次 items 目录") from exc
    return str(Path("items") / relative)


def write_batch_indexes(batch_dir: Path, manifest: Dict[str, Any]) -> None:
    rows = []
    html_rows = []
    for item in manifest.get("items") or []:
        position = item.get("position", "")
        source_type = _markdown_cell(item.get("source_type"))
        source_id = _markdown_cell(item.get("source_id"))
        status = _markdown_cell(item.get("status"))
        package_dir = str(item.get("package_dir") or "")
        label = Path(package_dir).name if package_dir else source_id
        escaped_label = _markdown_cell(label).replace("[", "\\[").replace("]", "\\]")
        href = quote(f"{package_dir}/summary.html", safe="/") if package_dir else ""
        package_link = f"[{escaped_label}]({href})" if package_dir else source_id
        error = _markdown_cell(item.get("error"))
        rows.append(f"| {position} | {source_type} | {package_link} | {status} | {error} |")

        safe_id = html.escape(label)
        if package_dir:
            safe_href = html.escape(href, quote=True)
            html_id = f'<a href="{safe_href}">{safe_id}</a>'
        else:
            html_id = safe_id
        html_rows.append(
            "<tr>"
            f"<td>{html.escape(str(position))}</td>"
            f"<td>{html.escape(str(item.get('source_type') or ''))}</td>"
            f"<td>{html_id}</td>"
            f"<td>{html.escape(str(item.get('status') or ''))}</td>"
            f"<td>{html.escape(str(item.get('error') or ''))}</td>"
            "</tr>"
        )

    markdown = (
        "# 媒体内容批次分析\n\n"
        f"- 平台：{_markdown_cell(manifest.get('platform'))}\n"
        f"- 列表：{_markdown_cell(manifest.get('list_type'))}\n"
        f"- 排序依据：{_markdown_cell(manifest.get('order_basis'))}\n"
        f"- 状态：{_markdown_cell(manifest.get('status'))}\n\n"
        "| 序号 | 类型 | 来源/分析包 | 状态 | 错误 |\n"
        "| ---: | --- | --- | --- | --- |\n"
        + "\n".join(rows)
        + "\n"
    )
    (batch_dir / "index.md").write_text(markdown, encoding="utf-8")

    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
  <title>媒体内容批次分析</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 1080px; line-height: 1.6; padding: 0 1rem; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border: 1px solid #d0d7de; padding: .55rem; text-align: left; vertical-align: top; }}
    th {{ background: #f6f8fa; }}
  </style>
</head>
<body>
  <main>
    <h1>媒体内容批次分析</h1>
    <p>平台：{html.escape(str(manifest.get('platform') or ''))}；列表：{html.escape(str(manifest.get('list_type') or ''))}；状态：{html.escape(str(manifest.get('status') or ''))}</p>
    <table>
      <thead><tr><th>序号</th><th>类型</th><th>来源/分析包</th><th>状态</th><th>错误</th></tr></thead>
      <tbody>{''.join(html_rows)}</tbody>
    </table>
  </main>
</body>
</html>
"""
    (batch_dir / "index.html").write_text(document, encoding="utf-8")


def initialize_batch(
    batch_dir: Path,
    collection: CollectionResult,
    *,
    requested_limit: int,
    focus: str,
) -> Dict[str, Any]:
    batch_dir = Path(batch_dir).expanduser().resolve()
    batch_dir.mkdir(parents=True, exist_ok=False)
    (batch_dir / "items").mkdir()
    created_at = now_iso()
    manifest: Dict[str, Any] = {
        "schema_version": "1.0",
        "package_type": BATCH_PACKAGE_TYPE,
        "platform": "douyin",
        "list_type": collection.list_type,
        "order_basis": collection.order_basis,
        "requested_limit": int(requested_limit),
        "discovered_count": len(collection.items),
        "collection_complete": bool(collection.is_complete),
        "collection_stop_reason": collection.stop_reason,
        "focus": str(focus or ""),
        "status": "queued",
        "created_at": created_at,
        "updated_at": created_at,
        "visual_calls_used": 0,
        "items": [
            {
                "position": item.position,
                "canonical_url": item.canonical_url,
                "source_id": item.source_id,
                "source_type": item.source_type,
                "status": "queued",
            }
            for item in collection.items
        ],
    }
    atomic_write_json(batch_dir / "batch-manifest.json", manifest)
    write_batch_indexes(batch_dir, manifest)
    return manifest


def load_batch_manifest(batch_dir: Path) -> Dict[str, Any]:
    path = batch_dir / "batch-manifest.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("package_type") != BATCH_PACKAGE_TYPE:
        raise ValueError("不是受支持的批次 manifest")
    if not isinstance(payload.get("items"), list):
        raise ValueError("批次 manifest.items 必须是数组")
    return payload


def _persist(batch_dir: Path, manifest: Dict[str, Any]) -> None:
    manifest["updated_at"] = now_iso()
    atomic_write_json(batch_dir / "batch-manifest.json", manifest)
    write_batch_indexes(batch_dir, manifest)


def run_batch(
    batch_dir: Path,
    analyze_item: Callable[[Dict[str, Any], Path, int], Dict[str, Any]],
    *,
    max_total_visual_calls: int,
    continue_on_error: bool,
) -> Dict[str, Any]:
    batch_dir = Path(batch_dir).expanduser().resolve()
    manifest = load_batch_manifest(batch_dir)
    items_root = (batch_dir / "items").resolve()
    items_root.mkdir(exist_ok=True)
    used = int(manifest.get("visual_calls_used") or 0)
    manifest["status"] = "running"
    _persist(batch_dir, manifest)

    for item in manifest["items"]:
        if not isinstance(item, dict):
            raise ValueError("批次 manifest 包含非对象条目")
        if item.get("status") in FINISHED_ITEM_STATUS:
            continue
        remaining = max_total_visual_calls - used
        if remaining <= 0:
            item.update(
                {
                    "status": "failed",
                    "error": "BATCH_BUDGET_EXHAUSTED",
                    "message": "批次视觉调用预算已耗尽",
                }
            )
            _persist(batch_dir, manifest)
            continue

        item["status"] = "running"
        item["attempts"] = int(item.get("attempts") or 0) + 1
        _persist(batch_dir, manifest)
        try:
            result = analyze_item(item, items_root, remaining)
            if not isinstance(result, dict):
                raise ValueError("单条分析结果必须是对象")
            calls = result.get("visual_calls_used", 0)
            if not isinstance(calls, int) or isinstance(calls, bool) or not 0 <= calls <= remaining:
                used = max_total_visual_calls
                raise ValueError("单条分析返回了无效的视觉调用计数")
            used += calls
            status = str(result.get("status") or "")
            returncode = int(result.get("returncode", 2))
            if status in FINISHED_ITEM_STATUS and returncode in {0, 3}:
                item["status"] = status
                item["package_dir"] = _relative_package_path(
                    batch_dir, str(result.get("package_dir") or "")
                )
                item.pop("error", None)
                item.pop("message", None)
            else:
                error = str(result.get("error") or "ANALYSIS_FAILED")
                item["status"] = "needs_user_action" if error in USER_ACTION_ERRORS else "failed"
                item["error"] = error
                item["message"] = sanitize_error_text(result.get("message") or "单条分析失败")[:1000]
        except Exception as exc:
            item["status"] = "failed"
            item["error"] = "INVALID_ANALYSIS_RESULT"
            item["message"] = sanitize_error_text(exc)[:1000]
        manifest["visual_calls_used"] = used
        _persist(batch_dir, manifest)
        if item["status"] in {"failed", "needs_user_action"} and not continue_on_error:
            break

    statuses = {str(item.get("status") or "") for item in manifest["items"] if isinstance(item, dict)}
    manifest["status"] = "completed" if statuses and statuses == {"completed"} else "partial"
    manifest["visual_calls_used"] = used
    manifest["completed_at"] = now_iso()
    _persist(batch_dir, manifest)
    return manifest
