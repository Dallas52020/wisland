# -*- coding: utf-8 -*-
"""本地音乐播放：扫描配置文件夹，用内置 miniaudio 引擎播放。

对外接口与 MediaService 一致（changed / cover_changed 信号 + 同名控制方法），
便于上层用同一套界面显示与仲裁。miniaudio 随程序自带，无需外部播放器。
"""
from __future__ import annotations

import os
import time
import traceback

from PySide6 import QtCore, QtGui

from wisland.core.config import cfg

AUDIO_EXTS = (".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".wma", ".ape")
SR = 44100


def folder_key(path) -> str:
    """T07R2_MUSIC_ROLLBACK: 音乐来源目录比较键（规范化大小写/分隔符；空目录返回空串）。"""
    s = str(path or "").strip()
    if not s:
        return ""
    try:
        return os.path.normcase(os.path.normpath(s))
    except Exception:  # noqa: BLE001
        return s


def _title_of(path: str) -> tuple[str, str]:
    name = os.path.splitext(os.path.basename(path))[0]
    for sep in (" - ", " – ", "_"):
        if sep in name:
            a, b = name.split(sep, 1)
            return b.strip(), a.strip()
    return name, ""


class LocalPlayer(QtCore.QObject):
    changed = QtCore.Signal(dict)
    cover_changed = QtCore.Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.engine = None
        self.tracks: list[str] = []
        self.index = -1
        self.playing = False
        self._paused_pos = 0.0
        self._resume_stamp = 0.0
        self._duration = 0.0
        self._device = None
        self._gen = None
        self._miniaudio = None
        self._err = ""
        self._loaded_folder = ""   # T07R2_MUSIC_ROLLBACK: 实际已加载的音乐来源目录（不以配置值为准）
        self._tick = QtCore.QTimer(self, interval=250, timeout=self._on_tick)
        self._tick.start()

    # ---------------- 曲目 ----------------
    def folder(self) -> str:
        return cfg.get("media.playlist_dir", "") or ""

    def loaded_folder(self) -> str:
        """实际最近一次 load_folder 加载的目录（用于重载/回滚时按运行态判断是否需恢复）。"""
        return self._loaded_folder

    def is_folder_loaded(self, path) -> bool:
        return folder_key(self._loaded_folder) == folder_key(path)

    def load_folder(self, path: str | None = None):
        d = path if path is not None else self.folder()
        d = str(d or "")
        self.stop()
        self._loaded_folder = d
        self.tracks = []
        self.index = -1
        if d and os.path.isdir(d):
            try:
                self.tracks = sorted(
                    os.path.join(d, f) for f in os.listdir(d)
                    if f.lower().endswith(AUDIO_EXTS)
                )
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        self._emit_cover()
        self._emit()

    @property
    def active(self) -> bool:
        return bool(self.tracks)

    # ---------------- 引擎 ----------------
    def _load_engine(self):
        if self.engine is not None:
            return True
        try:
            import miniaudio
            self.engine = miniaudio
            return True
        except Exception as e:  # noqa: BLE001
            self._err = f"播放引擎不可用：{e}"
            traceback.print_exc()
            return False

    def _position(self) -> float:
        if not self.playing:
            return self._paused_pos
        p = self._paused_pos + (time.monotonic() - self._resume_stamp)
        return min(p, self._duration) if self._duration > 0 else p

    def _start_at(self, pos: float):
        """（重）建解码流并从 pos 秒开始播放。"""
        if self.index < 0 or not self._load_engine():
            return
        try:
            if self._device is not None:
                self._device.stop()
                self._device.close()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        self._device = None
        self._gen = None
        try:
            info = self.engine.get_file_info(self.tracks[self.index])
            self._duration = float(info.duration)
            frame = int(max(0.0, pos) * SR)
            self._gen = self.engine.stream_file(self.tracks[self.index], seek_frame=frame)
            self._device = self.engine.PlaybackDevice(
                output_format=self.engine.SampleFormat.SIGNED16,
                nchannels=2, sample_rate=SR,
            )
            self._device.start(self._gen)
            self._paused_pos = max(0.0, pos)
            self._resume_stamp = time.monotonic()
            self.playing = True
            self._err = ""
        except Exception as e:  # noqa: BLE001
            self._err = f"播放失败：{e}"
            self.playing = False
            traceback.print_exc()

    # ---------------- 控制 ----------------
    def play_pause(self):
        if not self.active or self.index < 0:
            if self.tracks:
                self.index = 0
                self._emit_cover()
            else:
                return
        if self.playing:
            self._paused_pos = self._position()
            self.playing = False
            try:
                if self._device is not None:
                    self._device.stop()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        else:
            self._start_at(self._paused_pos)
        self._emit()

    def next(self):
        if not self.active:
            return
        was = self.playing or self.index < 0
        self.index = (self.index + 1) % len(self.tracks)
        self._paused_pos = 0.0
        self._emit_cover()
        if was:
            self._start_at(0.0)
        self._emit()

    def prev(self):
        if not self.active:
            return
        was = self.playing or self.index < 0
        self.index = (self.index - 1) % len(self.tracks)
        self._paused_pos = 0.0
        self._emit_cover()
        if was:
            self._start_at(0.0)
        self._emit()

    def play_index(self, i: int):
        """MUSIC_PAGE: 直接播放列表中的第 i 首。"""
        if not self.active:
            return
        i = int(i)
        if not (0 <= i < len(self.tracks)):
            return
        self.index = i
        self._paused_pos = 0.0
        self._emit_cover()
        self._start_at(0.0)
        self._emit()

    def seek(self, seconds: float):
        if not self.active or self.index < 0:
            return
        s = max(0.0, min(float(seconds), self._duration))
        if self.playing:
            self._start_at(s)
        else:
            self._paused_pos = s
        self._emit()

    def pause(self):
        """给系统媒体让位：只暂停，不改曲目。"""
        if self.playing:
            self._paused_pos = self._position()
            self.playing = False
            try:
                if self._device is not None:
                    self._device.stop()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self._emit()

    def stop(self):
        self.playing = False
        self._paused_pos = 0.0
        try:
            if self._device is not None:
                self._device.stop()
                self._device.close()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        self._device = None
        self._gen = None

    # ---------------- 状态 ----------------
    def state(self) -> dict:
        if self.index < 0:
            return {
                "has_session": False, "app_id": "", "app_name": "", "title": "",
                "artist": "", "album": "", "playing": False, "position": 0.0,
                "duration": 0.0, "stamp": time.monotonic(), "can_prev": False,
                "can_next": False, "song_id": "", "source": "local",
            }
        title, artist = _title_of(self.tracks[self.index])
        if self._err:
            title = self._err
        return {
            "has_session": True, "app_id": "local", "app_name": "本地音乐",
            "title": title, "artist": artist, "album": "", "playing": self.playing,
            "position": self._position(), "duration": self._duration,
            "stamp": time.monotonic(), "can_prev": True, "can_next": True,
            "song_id": self.tracks[self.index], "source": "local",
        }

    def _emit(self):
        self.changed.emit(self.state())

    def _emit_cover(self):
        """本地文件暂用默认封面（卡片自带音乐图标），发 None 清空系统媒体封面。"""
        self.cover_changed.emit(None)

    def _on_tick(self):
        if not self.playing:
            return
        # 播放到末尾自动下一首
        if self._duration > 0 and self._position() >= self._duration - 0.15:
            self.next()


class PlaybackController(QtCore.QObject):
    """统一播放入口：默认走系统媒体；点卡片上的键切到本地文件夹；网易云一开始播放自动切回。

    对外暴露的 changed / cover_changed 信号与控制方法与 MediaService 一致，
    上层界面和仲裁前无需知道当前是哪一个源在发声。
    """
    changed = QtCore.Signal(dict)
    cover_changed = QtCore.Signal(object)

    def __init__(self, system, local, parent=None):
        super().__init__(parent)
        self.system = system
        self.local = local
        self.active = "system"          # 'system' | 'local'
        self._sys_playing = False
        self.system.changed.connect(self._on_system)
        self.system.cover_changed.connect(self._on_system_cover)
        self.local.changed.connect(self._on_local)
        self.local.cover_changed.connect(self._on_local_cover)

    # ---- 状态转发 ----
    def _on_system(self, st):
        playing = bool(st.get("playing") and st.get("title"))
        # 网易云从「停」变「播」的那一刻抢回，避免本地播放时被一直播放的系统源反复打断
        if playing and not self._sys_playing and self.active == "local":
            # 先切路由再暂停，避免向界面闪一帧本地暂停态
            self.active = "system"
            self.local.pause()
        self._sys_playing = playing
        if self.active == "system":
            self.changed.emit(st)

    def _on_local(self, st):
        if self.active == "local":
            self.changed.emit(st)

    def _on_system_cover(self, img):
        if self.active == "system":
            self.cover_changed.emit(img)

    def _on_local_cover(self, img):
        if self.active == "local":
            self.cover_changed.emit(img)

    # ---- 控制：点卡片先把控制权切到本地 ----
    def _to_local(self):
        was = self.active
        self.active = "local"
        # 接管时先停掉系统源，避免两边同时出声；随后的本地操作会各自发状态
        if was == "system" and self._sys_playing:
            try:
                self.system.play_pause()   # MediaService 只有切换键
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self._sys_playing = False

    def play_pause(self):
        if self.active == "local":
            self.local.play_pause()
        else:
            self._to_local()
            self.local.play_pause()

    def next(self):
        if self.active != "local":
            self._to_local()
        self.local.next()

    def prev(self):
        if self.active != "local":
            self._to_local()
        self.local.prev()

    def play_index(self, i: int):
        """MUSIC_PAGE: 音乐页播放列表点选曲目（接管为本地播放源）。"""
        if self.active != "local":
            self._to_local()
        self.local.play_index(i)

    def seek(self, seconds: float):
        if self.active != "local":
            self._to_local()
        self.local.seek(seconds)
