# -*- coding: utf-8 -*-
"""录音服务：SoundCard 采集麦克风（可配置系统回环），写 16-bit PCM WAV。

参考开源项目 lukmay/QuickAudioRecorder（MIT License）的后台线程采集、
采样率/声道回退与设备中断时保留已录内容等思路，按 Wisland 现有
SoundCard 运行环境独立实现，不新增依赖。
"""
from __future__ import annotations

import threading
import time
import wave

from PySide6 import QtCore

from ..core.config import DATA_DIR, cfg


class AudioRecordService(QtCore.QObject):
    """后台录音到 data/recordings/*.wav。"""

    running_changed = QtCore.Signal(bool)
    finished = QtCore.Signal(str)
    error = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False
        self._stop_evt = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._running

    @staticmethod
    def _source_mode(source: str | None = None) -> str:
        raw = source if source is not None else cfg.get("recorder.audio_source", "mic")
        raw = str(raw or "mic").strip().lower()
        return "loopback" if raw == "loopback" else "mic"

    @staticmethod
    def _pick_device(source: str):
        import soundcard as sc
        if source == "loopback":
            speaker = sc.default_speaker()
            if speaker is None:
                raise RuntimeError("没有可用的默认扬声器")
            devices = [d for d in sc.all_microphones(include_loopback=True)
                       if getattr(d, "isloopback", False)]
            for dev in devices:
                if dev.id == speaker.id or dev.name == speaker.name:
                    return dev
            if devices:
                return devices[0]
            raise RuntimeError("默认输出设备不支持系统声音采集")
        mic = sc.default_microphone()
        if mic is None:
            raise RuntimeError("没有可用的麦克风")
        return mic

    def available(self, source: str | None = None) -> tuple[bool, str]:
        try:
            import numpy  # noqa: F401
            import soundcard  # noqa: F401
        except Exception:  # noqa: BLE001
            return False, "缺少录音组件"
        try:
            self._pick_device(self._source_mode(source))
        except Exception as e:  # noqa: BLE001
            return False, f"找不到录音设备：{e}"
        return True, ""

    @staticmethod
    def _open_recorder(device):
        """按 48k/44.1k/96k/32k 与单/双声道尝试打开录音设备。"""
        last_err = None
        try:
            max_ch = max(1, int(getattr(device, "channels", 1) or 1))
        except Exception:  # noqa: BLE001
            max_ch = 1
        channels = list(dict.fromkeys((1, min(2, max_ch))))
        for sr in (48000, 44100, 96000, 32000):
            for ch in channels:
                cm = None
                try:
                    cm = device.recorder(samplerate=sr, channels=ch, blocksize=2048)
                    rec = cm.__enter__()
                    return sr, ch, rec, cm
                except Exception as e:  # noqa: BLE001
                    last_err = e
                    if cm is not None:
                        try:
                            cm.__exit__(type(e), e, None)
                        except Exception:  # noqa: BLE001
                            pass
        raise RuntimeError(str(last_err) or "无法打开录音设备")

    def start(self, source: str | None = None):
        with self._lock:
            if self._running:
                return
            src = self._source_mode(source)
            ok, msg = self.available(src)
            if not ok:
                self.error.emit(msg)
                return
            self._stop_evt.clear()
            self._running = True
            self._thread = threading.Thread(target=self._run, args=(src,), daemon=True, name="AudioRecorder")
            self._thread.start()
            self.running_changed.emit(True)

    def stop(self, wait: bool = False):
        with self._lock:
            if not self._running:
                return
            self._stop_evt.set()
            t = self._thread
        if wait and t is not None and t is not threading.current_thread():
            t.join(timeout=10.0)

    def _run(self, source: str):
        import numpy as np
        out_path = None
        wf = None
        ctx = None
        frames = 0
        err = ""
        try:
            device = self._pick_device(source)
            sr, channels, rec, ctx = self._open_recorder(device)
            folder = DATA_DIR / "recordings"
            folder.mkdir(parents=True, exist_ok=True)
            base = "录音_%s" % time.strftime("%Y%m%d_%H%M%S")
            out_path = folder / (base + ".wav")
            idx = 2
            while out_path.exists():
                out_path = folder / (f"{base}_{idx}.wav")
                idx += 1
            wf = wave.open(str(out_path), "wb")
            wf.setnchannels(channels)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            while not self._stop_evt.is_set():
                data = rec.record(numframes=2048)
                if data is None or len(data) == 0:
                    continue
                arr = np.asarray(data, dtype=np.float32)
                if arr.ndim == 1:
                    arr = arr[:, None]
                if arr.shape[1] != channels:
                    if arr.shape[1] > channels:
                        arr = arr[:, :channels]
                    else:
                        arr = np.repeat(arr, channels, axis=1)[:, :channels]
                arr = np.nan_to_num(arr)
                pcm = (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2")
                wf.writeframes(pcm.tobytes())
                frames += int(arr.shape[0])
        except Exception as e:  # noqa: BLE001
            err = str(e) or type(e).__name__
        finally:
            if wf is not None:
                try:
                    wf.close()
                except Exception:  # noqa: BLE001
                    pass
            if ctx is not None:
                try:
                    ctx.__exit__(None, None, None)
                except Exception:  # noqa: BLE001
                    pass
            good = out_path is not None and out_path.exists() and frames > 0 and out_path.stat().st_size > 44
            if not good and out_path is not None and out_path.exists():
                try:
                    out_path.unlink()
                except OSError:
                    pass
            with self._lock:
                self._running = False
            self.running_changed.emit(False)
            if good:
                self.finished.emit(str(out_path))
                if err:
                    self.error.emit(f"录音中断，已保存已录部分：{err}")
            elif err:
                self.error.emit(f"录音失败：{err}")
            else:
                self.error.emit("录音未生成文件")
