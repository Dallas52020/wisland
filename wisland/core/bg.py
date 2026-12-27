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
    """RC01: 网络/辅助后台任务线程使用 daemon 且不加入 concurrent.futures 的退出 join 表，
    避免应用退出时被最长 12 秒的网络校验/下载任务拖住而残留进程；
    运行期间仍保持最大并发数限制与原有回调语义。

    RC01-R2 兼容性说明：本实现依赖 CPython 3.12 concurrent.futures.thread 的私有实现
    （_worker / _work_queue / _idle_semaphore / _shutdown / _threads / _max_workers /
    _thread_name_prefix / _initializer / _initargs），仅在内置 Python 3.12.10 实测；
    若未来小幅升级导致私有属性缺失，会回退到标准 ThreadPoolExecutor（退出时可能等待网络任务，
    但不会崩溃）。升级 Python 大版本前应重新验证本类与退出测试。"""

    def _adjust_thread_count(self):
        try:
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
        except (AttributeError, TypeError):
            # 未来 Python 私有实现变化时的安全回退：不崩溃，按标准线程池运行
            try:
                super()._adjust_thread_count()
            except Exception:  # noqa: BLE001
                pass


class DataTaskCancelled(Exception):
    """RC01-R2: 关键数据文件任务收到应用退出的安全取消信号。"""


_pool = _DaemonThreadPool(max_workers=8, thread_name_prefix="wisland")
# RC01-R2: 用户数据/关键文件任务使用独立线程池（非 daemon），退出时停止接收新任务、
# 取消未开始任务并在安全取消/完成后等待结束，避免强制终止中转站复制、索引或图片写入。
_data_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="wisland-data")
_data_cancel = threading.Event()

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


def _make_task(fn: Callable, args: tuple, on_done, on_error):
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
    return task


def run_bg(fn: Callable, *args, on_done: Callable | None = None, on_error: Callable | None = None):
    """网络/辅助后台执行 fn(*args)；完成后在主线程调用 on_done(result) / on_error(exc)。

    RC01-R2: 该线程池为可取消 daemon 池，适用于网络请求、检查/下载/校验更新包、只读查询等待；
    退出时中止不会破坏用户原始文件。关键用户数据写入请使用 run_data_bg()。
    """
    return _pool.submit(_make_task(fn, args, on_done, on_error))


def data_cancel_requested() -> bool:
    """关键数据任务是否已收到应用退出安全取消信号。"""
    return _data_cancel.is_set()


def run_data_bg(fn: Callable, *args, on_done: Callable | None = None, on_error: Callable | None = None):
    """关键文件/用户数据后台执行 fn(*args)；完成后在主线程调用 on_done / on_error。

    RC01-R2: 使用独立非 daemon 线程池；退出时停止接收新任务并等待进行中的关键任务
    安全取消或完成，不得用强制终止线程处理用户文件复制/移动/索引写入。
    """
    if _data_cancel.is_set():
        return None
    try:
        return _data_pool.submit(_make_task(fn, args, on_done, on_error))
    except RuntimeError:
        return None


def shutdown(wait: bool = False) -> None:
    """应用退出：先安全停止关键数据任务（等待安全取消/完成），再取消网络/辅助任务。

    - 关键数据池：置安全取消信号（中转站复制循环检查后清理临时文件并保留原文件），
      取消尚未开始的任务，并等待正在运行的关键任务结束；
    - 网络/辅助池：取消尚未开始任务，运行中的 daemon 线程不阻塞进程退出。
    """
    _data_cancel.set()
    try:
        _data_pool.shutdown(wait=True, cancel_futures=True)
    except Exception:  # noqa: BLE001
        pass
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
