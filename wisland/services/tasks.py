# -*- coding: utf-8 -*-
"""任务清单：本地 JSON 持久化的简单待办服务。"""
from __future__ import annotations

import json
import threading
import time
import uuid

from PySide6 import QtCore

from ..core.config import DATA_DIR

STORE_PATH = DATA_DIR / "tasks.json"
TEXT_MAX = 200
# 任务分类：一列一个分类；旧数据没有 category 字段时归入第一列
CATEGORIES = [("work", "工作"), ("life", "生活")]
DEFAULT_CATEGORY = CATEGORIES[0][0]
CATEGORY_IDS = {cid for cid, _ in CATEGORIES}


class TaskService(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.RLock()
        self._items: list[dict] = []
        self._load()

    def _load(self):
        try:
            raw = json.loads(STORE_PATH.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError, OSError):
            raw = []
        items = []
        if isinstance(raw, list):
            for it in raw:
                if not isinstance(it, dict):
                    continue
                text = " ".join(str(it.get("text") or "").split())
                if not text:
                    continue
                cat = str(it.get("category") or DEFAULT_CATEGORY)
                if cat not in CATEGORY_IDS:
                    cat = DEFAULT_CATEGORY
                items.append({
                    "id": str(it.get("id") or uuid.uuid4().hex[:10]),
                    "text": text[:TEXT_MAX],
                    "category": cat,
                    "done": bool(it.get("done", False)),
                    "created_at": float(it.get("created_at") or time.time()),
                })
        with self._lock:
            self._items = items

    def _save_locked(self):
        try:
            STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(self._items, ensure_ascii=False, indent=2)
            tmp = STORE_PATH.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(STORE_PATH)
        except OSError:
            pass

    def items(self, category: str | None = None) -> list[dict]:
        with self._lock:
            out = [dict(it) for it in self._items]
        if category is not None:
            out = [it for it in out if it.get("category") == category]
        return out

    def add(self, text: str, category: str = DEFAULT_CATEGORY) -> dict | None:
        text = " ".join((text or "").split())
        if not text:
            return None
        if category not in CATEGORY_IDS:
            category = DEFAULT_CATEGORY
        with self._lock:
            it = {
                "id": uuid.uuid4().hex[:10],
                "text": text[:TEXT_MAX],
                "category": category,
                "done": False,
                "created_at": time.time(),
            }
            self._items.insert(0, it)
            self._save_locked()
        self.changed.emit()
        return dict(it)

    def toggle(self, iid: str, done: bool | None = None) -> bool:
        changed = False
        with self._lock:
            for it in self._items:
                if it.get("id") == iid:
                    want = (not bool(it.get("done"))) if done is None else bool(done)
                    if bool(it.get("done")) != want:
                        it["done"] = want
                        changed = True
                        self._save_locked()
                    break
        if changed:
            self.changed.emit()
        return changed

    def remove(self, iid: str) -> bool:
        with self._lock:
            n = len(self._items)
            self._items = [it for it in self._items if it.get("id") != iid]
            removed = len(self._items) != n
            if removed:
                self._save_locked()
        if removed:
            self.changed.emit()
        return removed

    def clear_completed(self) -> int:
        with self._lock:
            old = len(self._items)
            self._items = [it for it in self._items if not it.get("done")]
            n = old - len(self._items)
            if n:
                self._save_locked()
        if n:
            self.changed.emit()
        return n
