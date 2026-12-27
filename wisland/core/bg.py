# -*- coding: utf-8 -*-
"""后台执行小工具：线程池跑阻塞任务，结果通过 Qt 信号回到主线程。"""
from __future__ import annotations

import subprocess
import threading
import traceback
import weakref
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import thread as _cf_thread
from typing import Callable

from PySide6 import QtCore


class _DaemonThreadPool(ThreadPoolExecutor):
    """RC01: 后台任务线程使用 daemon 且不加入 concurrent.futures 的退出 join 表，
    避免应用退出时被最长 12 秒的网络校验/下载任务拖住而残留进程；
    运行期间仍保持最大并发数限制与原有回调语义。"""

    def _adjust_thread_count(self):
        if self._idle_semaphore.acquire(timeout=0):
            return

        def weakref_cb(_, q=self._work_queue):
            q.put(None)

        if self._shutdown:
            return
        num_threads = len(self._threads)
        if num_threads < self._max_workers:
            thread_name = "%s_%d" % (self._thread_name_prefix or self, num_threads)
            t = threading.Thread(name=thread_name, target=_cf_thread._worker,
                                 args=(weakref.ref(self, weakref_cb), self._work_queue,
                                       self._initializer, self._initargs))
            t.daemon = True
            t.start()
            self._threads.add(t)


_pool = _DaemonThreadPool(max_workers=8, thread_name_prefix="wisland")

CREATE_NO_WINDOW = 0x08000000


class _Invoker(QtCore.QObject):
    call = QtCore.Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(lambda fn: fn(), QtCore.Qt.ConnectionType.QueuedConnection)


_invoker: _Invoker | None = None


def init() -> None:
    """必须在主线程、QApplication 创建之后调用一次（让调度对象归属主线程）。"""
    global _invoker
    if _invoker is None:
        _invoker = _Invoker()
        app = QtCore.QCoreApplication.instance()
        if app is not None:
            _invoker.moveToThread(app.thread())


def ui(fn: Callable[[], None]) -> None:
    """在主线程执行 fn（可在任意线程调用）。"""
    if _invoker is None:
        init()
    _invoker.call.emit(fn)


def run_bg(fn: Callable, *args, on_done: Callable | None = None, on_error: Callable | None = None):
    """后台执行 fn(*args)；完成后在主线程调用 on_done(result) / on_error(exc)。"""
    def task():
        try:
            res = fn(*args)
        except Exception as e:  # noqa: BLE001
            if on_error:
                # 调用方自己处理错误（例如后端没启动、网络超时）：不再打印整段堆栈
                ui(lambda e=e: on_error(e))
            else:
                traceback.print_exc()
            return
        if on_done:
            ui(lambda: on_done(res))
    return _pool.submit(task)


def shutdown(wait: bool = False) -> None:
    """应用退出时取消尚未开始的任务；运行中的 daemon 线程不阻塞进程退出。"""
    try:
        _pool.shutdown(wait=bool(wait), cancel_futures=True)
    except Exception:  # noqa: BLE001
        pass


def run_hidden(args, timeout: float = 10.0, **kw) -> subprocess.CompletedProcess:
    """无窗口执行命令行（netsh 等），输出按系统编码解码。"""
    return subprocess.run(args, capture_output=True, timeout=timeout,
                          creationflags=CREATE_NO_WINDOW, **kw)


def launch(path: str, args: list[str] | None = None) -> bool:
    """启动外部程序（不等待）。"""
    import os
    try:
        if path.lower().endswith((".exe", ".bat", ".cmd")):
            subprocess.Popen([path, *(args or [])], cwd=os.path.dirname(path) or None,
                             creationflags=0x00000008 | 0x00000200)  # DETACHED | NEW_PROCESS_GROUP
        else:
            os.startfile(path)  # noqa: S606
        return True
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return False
