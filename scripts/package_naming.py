"""Readable package names; source identity stays in the manifest."""

from __future__ import annotations

import copy
import json
import re
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path

try:
    from .batch_orchestrator import load_batch_manifest, write_batch_indexes
    from .package_tool import atomic_write_json
except ImportError:
    from batch_orchestrator import load_batch_manifest, write_batch_indexes
    from package_tool import atomic_write_json


def folder_title(value: str) -> str:
    """Sanitize a title, without pretending truncation is semantic summarization."""
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r"https?://\S+", "", value)
    value = re.sub(r"(?:^|\s)#[^\s]+", " ", value)
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", value)
    value = re.sub(r"\s+", " ", value).strip(" ._")[:40].rstrip(" ._")
    if not value or value.isdecimal():
        return "待命名内容"
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", value, re.I):
        value = "_" + value
    return value


@contextmanager
def _naming_lock(parent: Path):
    # Coordinate CLI workers on macOS, Linux and Windows without extra packages.
    lock = parent / ".mcu-package-naming.lock"
    for attempt in range(200):
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if attempt == 199:
                raise RuntimeError(f"目录命名被占用：{lock}；确认无任务运行后再检查残留锁") from None
            time.sleep(0.01)
    try:
        yield
    finally:
        lock.rmdir()


def _available_path(parent: Path, title: str) -> Path:
    for number in range(1, 10001):
        name = title if number == 1 else f"{title}（{number}）"
        candidate = parent / name
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
    raise RuntimeError("同名理解包过多，请选择更具体的标题")


def create_package_dir(parent: Path, title: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    with _naming_lock(parent):
        root = _available_path(parent, folder_title(title))
        root.mkdir()
        return root


def rename_package(root: Path, title: str) -> Path:
    """Rename a reviewed package, preserving relative evidence and batch links."""
    if root.is_symlink():
        raise ValueError("不对符号链接理解包改名")
    root = root.expanduser().resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("package_type") != "media-analysis-package":
        raise ValueError("不是受支持的媒体理解包")
    name = folder_title(title)
    with _naming_lock(root.parent):
        batch_dir = root.parent.parent
        batch_path = batch_dir / "batch-manifest.json"
        batch = None
        if root.parent.name == "items" and batch_path.exists():
            batch = load_batch_manifest(batch_dir)
            if batch.get("status") == "running":
                raise RuntimeError("批次仍在运行，请结束采集分析后再按内容标题改名")
        if root.name == name or re.fullmatch(re.escape(name) + r"（(?:[2-9]|[1-9]\d+)）", root.name):
            return root
        target = _available_path(root.parent, name)
        updated = copy.deepcopy(batch)
        if updated is not None:
            relative = root.relative_to(batch_dir).as_posix()
            matches = [item for item in updated["items"] if item.get("package_dir") == relative]
            if not matches:
                raise ValueError("批次未登记该理解包，未改名；请先核对批次路径")
            for item in matches:
                item["package_dir"] = target.relative_to(batch_dir).as_posix()
        root.rename(target)
        stored = False
        try:
            if updated is not None:
                atomic_write_json(batch_path, updated)
                stored = True
                write_batch_indexes(batch_dir, updated)
        except OSError:
            target.rename(root)
            if stored:
                atomic_write_json(batch_path, batch)
                write_batch_indexes(batch_dir, batch)
            raise
        return target
