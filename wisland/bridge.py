# -*- coding: utf-8 -*-
"""灵动小鲸 <-> Harness 通信底座（客户端侧）。

通过本地桥接插件 @local/dsh-whale-bridge 暴露的只读接口读取 Harness 状态。
该接口由插件自己注册，不走 Harness 的临时启动凭据，重启后依然可用。
网络请求走 QNetworkAccessManager，异步、不阻塞灵动岛主线程。
"""
from __future__ import annotations

import json

from PySide6 import QtCore, QtNetwork

HARNESS_BASE_URL = "http://127.0.0.1:56890"


class HarnessBridge(QtCore.QObject):
    """定时轮询 Harness 在线状态；状态翻转时发信号，未来对话/余额从这里扩展。"""

    online_changed = QtCore.Signal(bool)
    status_changed = QtCore.Signal(dict)

    def __init__(self, base_url: str = HARNESS_BASE_URL, interval_ms: int = 6000, parent=None):
        super().__init__(parent)
        self.base_url = (base_url or "").rstrip("/")
        self.online = False
        self.profile = ""
        self.last_ts = 0
        self._nam = QtNetwork.QNetworkAccessManager(self)
        self._timer = QtCore.QTimer(self, interval=max(1000, interval_ms), timeout=self._poll)
        self._pending = False

    def start(self):
        self._poll()
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def _poll(self):
        if self._pending:
            return
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(self.base_url + "/whale-bridge/api/status"))
        try:
            req.setTransferTimeout(1500)  # PySide6 6.4+
        except Exception:  # noqa: BLE001
            pass
        self._pending = True
        reply = self._nam.get(req)
        reply.finished.connect(lambda r=reply: self._done(r))

    def _done(self, reply):
        ok = False
        value = {}
        try:
            if reply.isOpen() and reply.error() == QtNetwork.QNetworkReply.NetworkError.NoError:
                raw = bytes(reply.readAll()).decode("utf-8", "ignore")
                payload = json.loads(raw)
                value = payload.get("value") or {}
                ok = bool(payload.get("ok")) and bool(value.get("connected"))
            else:
                ok = False
        except Exception:  # noqa: BLE001
            ok = False
        finally:
            self._pending = False
            reply.deleteLater()
        if ok != self.online:
            self.online = ok
            self.online_changed.emit(ok)
        if ok:
            self.profile = str(value.get("profile", "") or "")
            try:
                self.last_ts = int(value.get("ts", 0) or 0)
            except Exception:  # noqa: BLE001
                self.last_ts = 0
        self.status_changed.emit({"online": ok, "profile": self.profile})

    def say(self, text: str):
        """预留：把对话发给 Harness（后续在桥接插件加对应路由后启用）。"""
        raise NotImplementedError("对话通道将在下一阶段接入")
