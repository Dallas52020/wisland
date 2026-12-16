# -*- coding: utf-8 -*-
"""问问小鲸 · 对话服务。

只用一个模型：DeepSeek 对话快档（服务端返回 deepseek-flash，最快档）。
密钥从本机 DSH 凭据库读，读不到再退回环境变量；不写进配置、不进日志。
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import urllib.request

from PySide6 import QtCore

from ..core.config import DATA_DIR

API_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
CRED = pathlib.Path.home() / ".dsh" / ".credentials.yaml"
HISTORY_FILE = DATA_DIR / "chat_history.json"
SYSTEM_PROMPT = (
    "你是小鲸，长在大鹏（设计师）桌面上的助手。"
    "回答要短、直接、口语化，尽量不超过 60 个字，不要列长清单，不要客套。"
)
MAX_TOKENS = 220
HISTORY_TURNS = 8


def _api_key() -> str:
    try:
        text = CRED.read_text(encoding="utf-8", errors="ignore")
        found = re.findall(r"sk-[A-Za-z0-9_\-]{16,}", text)
        if found:
            return found[0]
    except Exception:  # noqa: BLE001
        pass
    return os.environ.get("DEEPSEEK_API_KEY", "").strip()


def _post(messages: list) -> str:
    key = _api_key()
    if not key:
        raise RuntimeError("没有可用的密钥")
    body = json.dumps({
        "model": MODEL,
        "messages": messages,
        "max_tokens": MAX_TOKENS,
        "temperature": 0.6,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data["choices"][0]["message"]["content"] or "").strip()


class _Worker(QtCore.QThread):
    reply = QtCore.Signal(str)
    failed = QtCore.Signal(str)

    def __init__(self, messages, parent=None):
        super().__init__(parent)
        self._messages = messages

    def run(self):
        try:
            self.reply.emit(_post(self._messages))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class ChatService(QtCore.QObject):
    reply = QtCore.Signal(str)
    failed = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._history = self._load_history()
        self._worker = None

    @staticmethod
    def _load_history() -> list:
        try:
            rows = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if not isinstance(rows, list):
                return []
            out = []
            for r in rows[-40:]:
                if isinstance(r, dict) and r.get("role") in ("user", "assistant") and isinstance(r.get("content"), str):
                    out.append({"role": r["role"], "content": r["content"]})
            return out
        except Exception:  # noqa: BLE001
            return []

    def _save_history(self):
        try:
            HISTORY_FILE.parent.mkdir(exist_ok=True)
            tmp = HISTORY_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._history, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, HISTORY_FILE)
        except Exception:  # noqa: BLE001
            pass

    def ask(self, text: str) -> bool:
        text = (text or "").strip()
        if not text:
            return False
        if self._worker is not None and self._worker.isRunning():
            return False
        self._history.append({"role": "user", "content": text})
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + self._history[-HISTORY_TURNS:]
        w = _Worker(msgs, self)
        w.reply.connect(self._on_reply)
        w.failed.connect(self._on_fail)
        w.finished.connect(w.deleteLater)
        self._worker = w
        w.start()
        return True

    def _on_reply(self, text: str):
        self._history.append({"role": "assistant", "content": text})
        if len(self._history) > 40:
            del self._history[:-20]
        self._save_history()
        self.reply.emit(text)

    def _on_fail(self, msg: str):
        if self._history and self._history[-1]["role"] == "user":
            self._history.pop()
            self._save_history()
        self.failed.emit(msg)

    def reset(self):
        self._history.clear()
        self._save_history()
