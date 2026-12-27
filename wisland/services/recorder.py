# -*- coding: utf-8 -*-
"""屏幕录制服务：mss 抓屏 + 内置 ffmpeg(libx264) 编码，纯本地、无水印。

录屏完全长在灵动岛内：点一下开始，再点一下停止，视频存到 data/recordings/。
依赖 mss 与 imageio-ffmpeg（自带 ffmpeg.exe，含 libx264）已随程序运行环境提供。
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path

from PySide6 import QtCore

from ..core.config import DATA_DIR


class RecordService(QtCore.QObject):
    """录制整块主屏到 mp4。start()/stop() 由界面按钮调用。"""

    running_changed = QtCore.Signal(bool)
    finished = QtCore.Signal(str)   # 视频完整路径
    error = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False
        self._stop_evt = threading.Event()
        self._thread = None
        self._proc = None
        self._out = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._running

    def available(self) -> tuple[bool, str]:
        try:
            import mss  # noqa: F401
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            if not ffmpeg or not os.path.exists(ffmpeg):
                return False, "缺少录屏编码组件"
        except Exception:  # noqa: BLE001
            return False, "缺少录屏组件"
        return True, ""

    def start(self, fps: int = 30, monitor: int = 1):
        with self._lock:
            if self._running:
                return
            ok, msg = self.available()
            if not ok:
                self.error.emit(msg)
                return
            self._stop_evt.clear()
            self._running = True
            self._thread = threading.Thread(target=self._run, args=(int(fps), int(monitor)), daemon=True)
            self._thread.start()
            self.running_changed.emit(True)

    def stop(self, wait: bool = False):
        with self._lock:
            if not self._running:
                return
            self._stop_evt.set()
            t = self._thread
        if wait and t is not None and t is not threading.current_thread():
            t.join(timeout=25.0)

    def _run(self, fps: int, monitor: int):
        out_path = None
        proc = None
        sct = None
        try:
            import mss
            import imageio_ffmpeg

            sct = mss.mss()
            monitors = sct.monitors
            idx = monitor if 0 <= monitor < len(monitors) else 1
            mon = monitors[idx]
            w, h = int(mon["width"]), int(mon["height"])
            # yuv420p 要求宽高为偶数
            w -= w % 2
            h -= h % 2

            folder = DATA_DIR / "recordings"
            folder.mkdir(parents=True, exist_ok=True)
            out_path = folder / ("录屏_%s.mp4" % time.strftime("%Y%m%d_%H%M%S"))

            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo", "-pix_fmt", "bgra",
                "-s", "%dx%d" % (w, h), "-r", str(fps),
                "-i", "pipe:0", "-an",
                "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                str(out_path),
            ]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._proc = proc
            region = {"top": mon["top"], "left": mon["left"], "width": w, "height": h}
            interval = 1.0 / fps
            while not self._stop_evt.is_set():
                t0 = time.monotonic()
                frame = sct.grab(region)
                try:
                    proc.stdin.write(frame.bgra)
                except BrokenPipeError:
                    break
                dt = time.monotonic() - t0
                if dt < interval:
                    time.sleep(interval - dt)
        except Exception as e:  # noqa: BLE001
            self.error.emit("录屏失败：%s" % e)
        finally:
            try:
                if proc is not None and proc.stdin is not None:
                    proc.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            if proc is not None:
                try:
                    proc.wait(timeout=20)
                except Exception:  # noqa: BLE001
                    proc.kill()
            if sct is not None:
                try:
                    sct.close()
                except Exception:  # noqa: BLE001
                    pass
            self._proc = None
            self._running = False
            good = out_path is not None and out_path.exists() and out_path.stat().st_size > 1024
            self.running_changed.emit(False)
            if good:
                self.finished.emit(str(out_path))
            elif out_path is not None:
                self.error.emit("录屏未生成文件")
