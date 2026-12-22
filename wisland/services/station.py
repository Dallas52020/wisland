# -*- coding: utf-8 -*-
"""文件中转站：文件 / 图片 / 文本 / 链接的本地暂存与持久化。

存储：
- 文件/图片副本：DATA_DIR/staging/<id>_<原名>
- 索引：DATA_DIR/station.json
规则：
- 单文件 < 2GB 才允许暂存；文件夹暂不支持；
- 不设固定总量上限，写入前检查磁盘剩余空间（默认保留 1GB 安全余量）；
- 不做自动清理。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from PySide6 import QtCore, QtGui

from ..core.config import DATA_DIR, cfg

STATION_DIR = DATA_DIR / "staging"
STORE_PATH = DATA_DIR / "station.json"
MAX_FILE_BYTES = 2 * 1024 ** 3          # STATION_MAX_FILE: 单文件上限 2GB（< 2GB 支持）
TEXT_MAX = 200_000
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico", ".svg"}
_LINK_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)


def warn_count() -> int:
    try:
        return max(1, int(cfg.get("station.warn_count", 20) or 20))
    except Exception:  # noqa: BLE001
        return 20


def min_free_gb() -> float:
    try:
        return max(0.0, float(cfg.get("station.min_free_gb", 1.0) or 0.0))
    except Exception:  # noqa: BLE001
        return 1.0


def _is_link(text: str) -> bool:
    return bool(_LINK_RE.match((text or "").strip()))


def _safe_name(name: str) -> str:
    base = os.path.basename(str(name or "").replace("\\", "/")).strip() or "未命名"
    base = re.sub(r'[<>:"|?*\x00-\x1f]', "_", base)
    return base[:120]


class StationService(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, base_dir: Path | str | None = None, store_path: Path | str | None = None, parent=None):
        super().__init__(parent)
        self.dir = Path(base_dir) if base_dir is not None else STATION_DIR
        self.store = Path(store_path) if store_path is not None else STORE_PATH
        self._lock = threading.RLock()
        self._items: list[dict] = []
        self._load()

    # ---------------- persistence ----------------
    def _load(self):
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            self._items = []
            return
        items = []
        for d in data.get("items", []) if isinstance(data, dict) else []:
            try:
                kind = str(d.get("kind") or "")
                it = {
                    "id": str(d.get("id") or ""), "kind": kind, "name": str(d.get("name") or ""),
                    "text": str(d.get("text") or ""), "file": str(d.get("file") or ""),
                    "size": int(d.get("size") or 0), "added_at": float(d.get("added_at") or 0),
                }
                if not it["id"] or kind not in ("file", "image", "text", "link"):
                    continue
                if kind in ("file", "image"):
                    if not it["file"] or not (self.dir / it["file"]).is_file():
                        continue
                elif not it["text"]:
                    continue
                items.append(it)
            except Exception:  # noqa: BLE001
                continue
        self._items = items

    def _save_locked(self):
        self.store.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 1, "items": self._items}
        tmp = self.store.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.store)

    def _changed(self):
        self.changed.emit()

    # ---------------- queries ----------------
    def items(self) -> list[dict]:
        with self._lock:
            return [dict(i) for i in self._items]

    def get(self, item_id: str) -> dict | None:
        with self._lock:
            return next((dict(i) for i in self._items if i["id"] == item_id), None)

    def file_path(self, item: dict) -> Path | None:
        if item.get("kind") in ("file", "image") and item.get("file"):
            return self.dir / item["file"]
        return None

    def disk_free_gb(self) -> float:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            return shutil.disk_usage(self.dir).free / 1024 ** 3
        except Exception:  # noqa: BLE001
            return 0.0

    def _has_space(self, size: int) -> bool:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(self.dir).free
        except Exception:  # noqa: BLE001
            return False
        return free - int(size) >= int(min_free_gb() * 1024 ** 3)

    def _new_id(self) -> str:
        while True:
            iid = uuid.uuid4().hex[:12]
            if not any(i["id"] == iid for i in self._items):
                return iid

    # ---------------- add ----------------
    def add_text(self, text: str, kind: str | None = None) -> dict | None:
        text = (text or "").strip()
        if not text:
            return None
        if len(text) > TEXT_MAX:
            text = text[:TEXT_MAX]
        if kind not in ("text", "link"):
            kind = "link" if _is_link(text) else "text"
        with self._lock:
            it = {
                "id": self._new_id(), "kind": kind,
                "name": text if kind == "link" else text[:80].replace("\n", " "),
                "text": text, "file": "", "size": len(text.encode("utf-8")), "added_at": time.time(),
            }
            self._items.insert(0, it)
            self._save_locked()
        self._changed()
        return it

    def add_image(self, img: QtGui.QImage, name: str | None = None) -> dict:
        if img is None or img.isNull():
            raise ValueError("图片为空")
        if not self._has_space(max(1, img.sizeInBytes())):
            raise ValueError(f"磁盘剩余空间不足（需保留 {min_free_gb():g}GB）")
        with self._lock:
            iid = self._new_id()
            base = _safe_name(name or f"剪贴板图片_{time.strftime('%H%M%S')}.png")
            if not os.path.splitext(base)[1]:
                base += ".png"
            fn = f"{iid}_{base}"
            self.dir.mkdir(parents=True, exist_ok=True)
            dest = self.dir / fn
            tmp = self.dir / (fn + ".tmp.png")
            try:
                if not img.save(str(tmp), "PNG"):
                    raise OSError("保存图片失败")
                os.replace(tmp, dest)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            it = {
                "id": iid, "kind": "image", "name": base, "text": "", "file": fn,
                "size": dest.stat().st_size, "added_at": time.time(),
            }
            self._items.insert(0, it)
            self._save_locked()
        self._changed()
        return it

    def add_paths(self, paths, move: bool = False) -> dict:
        """加入本地文件/图片（<2GB，复制或移动）；返回 {'added': [...], 'errors': [...]}"""
        paths = [str(p) for p in (paths or []) if p]
        added: list[dict] = []
        errors: list[str] = []
        with self._lock:
            for raw in paths:
                p = Path(raw)
                name = p.name or raw
                try:
                    if not p.exists():
                        errors.append(f"文件不存在：{name}")
                        continue
                    if p.is_dir():
                        errors.append(f"暂不支持文件夹：{name}")
                        continue
                    size = p.stat().st_size
                    if size >= MAX_FILE_BYTES:
                        errors.append(f"{name} 达到 2GB 上限，暂不支持")
                        continue
                    if not self._has_space(size):
                        errors.append(f"磁盘剩余空间不足（需保留 {min_free_gb():g}GB）：{name}")
                        continue
                    iid = self._new_id()
                    fn = f"{iid}_{_safe_name(name)}"
                    self.dir.mkdir(parents=True, exist_ok=True)
                    dest = self.dir / fn
                    if move:
                        shutil.move(str(p), str(dest))
                    else:
                        shutil.copy2(p, dest)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"加入失败：{name}（{e}）")
                    continue
                kind = "image" if p.suffix.lower() in IMAGE_EXTS else "file"
                it = {
                    "id": iid, "kind": kind, "name": name, "text": "", "file": fn,
                    "size": int(size), "added_at": time.time(),
                }
                self._items.insert(0, it)
                added.append(it)
            if added:
                self._save_locked()
        if added:
            self._changed()
        return {"added": added, "errors": errors}

    def add_clipboard_item(self, item: dict):
        """剪贴板 → 中转站：接收 ClipboardService 的历史条目。"""
        kind = (item or {}).get("kind")
        if kind == "text":
            return self.add_text(item.get("text", ""))
        if kind == "image" and item.get("image_path"):
            p = Path(item["image_path"])
            if p.is_file():
                return self.add_paths([str(p)], move=False)
        return None

    # ---------------- remove / clear ----------------
    def remove(self, ids) -> int:
        ids = set(ids or [])
        removed = []
        with self._lock:
            kept = []
            for it in self._items:
                if it["id"] in ids:
                    removed.append(it)
                else:
                    kept.append(it)
            if not removed:
                return 0
            self._items = kept
            for it in removed:
                if it.get("file"):
                    try:
                        (self.dir / it["file"]).unlink(missing_ok=True)
                    except OSError:
                        pass
            self._save_locked()
        self._changed()
        return len(removed)

    def clear(self, ids=None) -> int:
        """ids=None 清空全部；否则只删除指定 id。"""
        if ids is not None:
            return self.remove(ids)
        with self._lock:
            all_items = list(self._items)
        return self.remove([i["id"] for i in all_items]) if all_items else 0
