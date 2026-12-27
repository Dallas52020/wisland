# -*- coding: utf-8 -*-
"""wisland 入口：创建服务、页面、灵动岛，把信号连成"活动"提示。"""
from __future__ import annotations

import copy
import os
import re
import sys
import time
import traceback
import winreg
from types import SimpleNamespace
from .bridge import HarnessBridge
from .ui.compact import CLOCK_BALL_IDS, FUNC_NAMES, FUNC_ORDER, WEATHER_DEFAULT_ITEMS, WEATHER_ITEM_IDS

from PySide6 import QtCore, QtGui, QtWidgets

from .core import bg
from .core.config import (CONFIG_PATH, DATA_DIR, ROOT, ball_add_mounted, ball_legacy_available_to_mounted,
                          ball_mounted_mirror, ball_move_mounted, ball_remove_mounted, ball_reorder_mounted,
                          cfg, expand, normalize_ball_mounted, station_drag_action)
from .core.version import VERSION

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s，,；;]+")
_SECRET_RE = re.compile(r"(?i)(api[_-]?key|token|secret|authorization|password)([\"'\s:=]+)([^\s\"'，,]{4,})")


def _safe_error_text(msg, limit: int = 48) -> str:
    """T07_FAIL_TEXT: 失败提示脱敏（隐藏本机路径与疑似密钥）并限制长度。"""
    t = str(msg or "").replace("\n", " ").strip()
    t = _PATH_RE.sub("…", t)
    t = _SECRET_RE.sub(r"\1\2***", t)
    return t[:limit]


class Actions(QtCore.QObject):
    """跨页面的动作（热键 / 快捷按钮共用）。"""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._trans_req = -1
        self._trans_show_page = False

    def translate_clipboard(self, show_page: bool = False):
        text = QtGui.QGuiApplication.clipboard().text().strip()
        if not text:
            self.ctx.island.activity({"glyph": _G().TRANSLATE, "title": "剪贴板里没有文字"}, 2.0)
            return
        self.translate_text(text, show_page)

    def translate_text(self, text: str, show_page: bool = False):
        from .ui.theme import G
        text = text.strip()[:4000]
        if not text:
            return
        rid = self.ctx.translate.translate(text)
        self._trans_req = rid
        self._trans_show_page = show_page
        self.ctx.pages["trans"].start(text, rid)
        isl = self.ctx.island
        if show_page:
            isl.expand("trans")
        elif not isl.expanded:
            isl.activity({"glyph": G.TRANSLATE, "title": "翻译中…", "sub": text[:30]}, 20)

    def on_translated(self, rid: int, out: str):
        from .ui.theme import G
        isl = self.ctx.island
        if rid != self._trans_req or isl.expanded:
            return
        first = " ".join(out.split())
        isl.activity({"glyph": G.TRANSLATE, "title": first[:60], "sub": ""}, min(12.0, 3.5 + len(first) * 0.12))

    def on_trans_failed(self, rid: int, err: str):
        from .ui.theme import G
        if rid == self._trans_req and not self.ctx.island.expanded:
            self.ctx.island.activity({"glyph": G.TRANSLATE, "title": "翻译失败", "sub": err}, 4)


def _G():
    from .ui.theme import G
    return G


AUTOSTART_ENABLED = "enabled"
AUTOSTART_DISABLED = "disabled"
AUTOSTART_UNKNOWN = "unknown"


def _read_autostart_reg() -> tuple[str | None, str]:
    """T08R3: 读取 HKCU 下 Run 键的 wisland 值。

    返回 (值或 None 表示不存在, 错误信息)；读取失败时错误信息非空（不等价于“已关闭”）。
    """
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            try:
                val, _typ = winreg.QueryValueEx(k, "wisland")
            except FileNotFoundError:
                return None, ""
            return str(val), ""
    except FileNotFoundError:
        return None, ""
    except PermissionError:
        return None, "权限不足，无法读取开机自启注册表"
    except OSError as exc:
        detail = _safe_error_text(str(exc), 24) if str(exc) else ""
        return None, "无法读取开机自启注册表" + (f"（{detail}）" if detail else "")
    except Exception as exc:  # noqa: BLE001
        return None, f"无法读取开机自启注册表（{_safe_error_text(str(exc), 24)}）"


def _registered_autostart() -> str:
    """兼容入口：尽力读取原始值；读取失败返回空串（状态判断请使用 autostart_state）。"""
    raw, err = _read_autostart_reg()
    return "" if err else (raw or "")


def autostart_state() -> tuple[str, str]:
    """T08R3: 真实开机自启状态三态：(enabled | disabled | unknown, 原因)。

    - enabled：注册表值存在且等于当前自启命令；
    - disabled：注册表值不存在或为其它命令（可确认未由本程序开启）；
    - unknown：读取注册表异常（权限/IO/其它），不得当作已关闭。
    """
    raw, err = _read_autostart_reg()
    if err:
        return AUTOSTART_UNKNOWN, err
    if raw is not None and raw.casefold() == _autostart_cmd().casefold():
        return AUTOSTART_ENABLED, ""
    return AUTOSTART_DISABLED, ""


def autostart_enabled() -> bool | None:
    """三态结果：True=已开启，False=已关闭（可确认），None=读取失败无法确认。"""
    st, _err = autostart_state()
    if st == AUTOSTART_ENABLED:
        return True
    if st == AUTOSTART_DISABLED:
        return False
    return None


def autostart_is_on() -> bool:
    """界面显示/读取用：仅确认已开启时返回 True（读取失败不显示为已开启，也不视为已关闭成功）。"""
    return autostart_state()[0] == AUTOSTART_ENABLED


def _autostart_cmd() -> str:
    pyw = ROOT / "runtime" / "pythonw.exe"
    if pyw.is_file():
        return f'"{pyw}" -B "{ROOT / "run.pyw"}"'
    wscript = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wscript.exe")
    return f'"{wscript}" "{ROOT / "wisland.vbs"}"'


def fix_autostart():
    """旧版本直接用 .venv/Scripts/pythonw.exe 自启：在 uv 创建的环境里会弹出终端窗口，
    关掉窗口灵动岛也会退出。检测到旧的命令就改成通过 wisland.vbs 启动。"""
    raw, err = _read_autostart_reg()
    if err:
        return
    cur = (raw or "").casefold()
    old_python = str(ROOT / ".venv" / "Scripts" / "pythonw.exe").casefold()
    if old_python in cur and str(ROOT / "run.pyw").casefold() in cur:
        apply_autostart(True)


def _write_autostart_reg(on: bool):
    """底层注册表写入（不吞异常）；由 apply_autostart / set_autostart 调用。"""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "wisland", 0, winreg.REG_SZ, _autostart_cmd())
        else:
            try:
                winreg.DeleteValue(k, "wisland")
            except FileNotFoundError:
                pass


def set_autostart(on: bool):
    """写入开机自启注册表；读取失败抛 OSError（不得当作已关闭），目标与真实状态一致时不写。"""
    on = bool(on)
    st, err = autostart_state()
    if st == AUTOSTART_UNKNOWN:
        raise OSError(err or "无法读取开机自启注册表")
    if (st == AUTOSTART_ENABLED) == on:
        return
    _write_autostart_reg(on)


def apply_autostart(on: bool) -> tuple[bool, str]:
    """T08R2/R3: 设置开机自启并回读真实注册表状态校验（三态读取失败绝不等价于已关闭）。

    - 写入前读取失败（unknown）：不写注册表、不判定成功，返回明确原因（即使目标为关闭）；
    - 目标与当前确认状态一致：直接成功、不写注册表；
    - 写入异常：返回失败原因，不误报成功；
    - 写入后回读失败/不一致：判定失败，不误报成功。
    """
    on = bool(on)
    st, st_err = autostart_state()
    if st == AUTOSTART_UNKNOWN:
        return False, (st_err or "无法读取开机自启注册表") + "（未确认当前状态，未修改开机自启）"
    if (st == AUTOSTART_ENABLED) == on:
        return True, ""
    err = ""
    try:
        _write_autostart_reg(on)
    except PermissionError:
        err = "权限不足，无法修改开机自启"
    except OSError as exc:
        detail = _safe_error_text(str(exc), 24) if str(exc) else ""
        err = "无法修改开机自启设置" + (f"（{detail}）" if detail else "")
    except Exception as exc:  # noqa: BLE001
        err = f"无法修改开机自启设置（{_safe_error_text(str(exc), 24)}）"
    st2, read_err = autostart_state()
    if st2 == AUTOSTART_UNKNOWN:
        extra = f"；{err}" if err else ""
        return False, "无法确认开机自启状态：" + (read_err or "回读注册表失败") + extra
    if (st2 == AUTOSTART_ENABLED) == on:
        return True, ""
    if not err:
        err = "开机自启设置未生效（注册表状态与目标不一致）"
    return False, err


def main():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Whisland.Desktop")
        try:
            # UNINSTALL_APP_MUTEX: 安装 / 卸载程序通过同名互斥量检测并关闭正在运行的灵动小鲸
            ctypes.windll.kernel32.CreateMutexW(None, False, "Whisland_SingleInstance_Mutex")
        except Exception:  # noqa: BLE001
            pass
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)  # ANIM_HR: 1ms 计时精度，保证高刷动画定时器准时触发
        except Exception:  # noqa: BLE001
            pass
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)
    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Whisland")
    app.setApplicationVersion(VERSION)
    from .ui.theme import register_fonts, ui_font
    register_fonts()
    app.setFont(ui_font(13))
    bg.init()

    lock = QtCore.QLockFile(str(DATA_DIR / "wisland.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        print("灵动小鲸 已在运行")
        return 0
    fix_autostart()

    from .services.audio import AudioService, BrightnessService
    from .services.clash import ClashService
    from .services.clipboard import ClipboardService
    from .services.mailcheck import MailCheckService
    from .services.media import MediaService
    from .services.localplayer import LocalPlayer, PlaybackController
    from .services.recorder import RecordService
    from .services.audio_recorder import AudioRecordService
    from .services.notify import NotifyService
    from .services.stocks import StockService
    from .services.system import RadioService, WindowService
    from .services.lyrics import LyricsService
    from .services.translate import TranslateService
    from .services.weather import WeatherService, beaufort, weather_glyph
    from .ui.island import Island
    from .ui.pages.home import HomePage, MessagesPage
    from .ui.pages.music import MusicPage
    from .ui.pages.info import StocksPage, WeatherPage
    from .ui.pages.system import ControlsPage, styled_menu
    from .ui.pages.tools import ClipboardPage, TranslatePage
    from .ui.pages.usage import UsagePage
    from .ui.pages.record import RecordPage
    from .ui.pages.grid import GridPage
    from .ui.pages.station import FileStationPage
    from .ui.pages.tasks import TaskPage
    from .ui.screenshot import ScreenshotOverlay, capture_desktop
    from .ui.theme import KIND_COLORS, THEME_NAMES, G, theme
    from .ui.widgets import glyph_pixmap

    ico_path = ROOT / "assets" / "whisland.ico"
    app_icon = QtGui.QIcon(str(ico_path)) if ico_path.is_file() else QtGui.QIcon()
    if app_icon.isNull():
        app_icon = QtGui.QIcon(glyph_pixmap(G.APPS, 32, QtGui.QColor("#4f8cff")))
    app.setWindowIcon(app_icon)

    theme.set_mode(cfg.get("island.theme", "auto"))
    ctx = SimpleNamespace()
    # T11R2: 会话级更新弹窗去重记录属于应用进程生命周期，跨设置面板重建/关闭/重开保持
    ctx.update_session = {"prompted": set(), "deferred": set()}
    try:
        from .core import updater as _updater_mod
        ctx.update_env = _updater_mod.detect_install_environment()
    except Exception:  # noqa: BLE001
        ctx.update_env = {"kind": "unknown", "official": False, "label": "无法确认运行环境",
                          "reason": "detect_failed"}
    ctx.system_media = MediaService()
    ctx.local_player = LocalPlayer()
    ctx.local_player.load_folder()
    ctx.media = PlaybackController(ctx.system_media, ctx.local_player)
    ctx.recorder = RecordService()
    ctx.audio_recorder = AudioRecordService()
    ctx.audio = AudioService()
    ctx.brightness = BrightnessService()
    ctx.radio = RadioService()
    ctx.windows = WindowService()
    ctx.notify = NotifyService()
    ctx.stocks = StockService()
    ctx.weather = WeatherService()
    ctx.clash = ClashService()
    ctx.translate = TranslateService()
    ctx.lyrics = LyricsService()
    ctx.clipboard = ClipboardService()
    ctx.mailcheck = MailCheckService()
    from .live.service import LiveService
    ctx.live = LiveService()
    from .learn.service import LearnService
    ctx.learn = LearnService()
    from .services.chat import ChatService
    ctx.chat = ChatService()
    from .services.station import StationService
    ctx.station = StationService()   # STATION_SERVICE: 文件中转站暂存服务
    from .services.tasks import TaskService
    ctx.tasks = TaskService()       # TASK_LIST: 任务清单服务
    ctx.actions = Actions(ctx)
    ctx.notify.opener = lambda path: ctx.windows.open_or_focus(path)
    ctx.windows.notice.connect(lambda t: ctx.island and ctx.island.activity({"glyph": _G().MESSAGE, "title": t}, 5.0))
    ctx.island = None

    ctx.media_cover = None   # MUSIC_PAGE: 最新封面图（音乐页切换时同步）
    pages = [HomePage(ctx), MusicPage(ctx), MessagesPage(ctx), StocksPage(ctx), WeatherPage(ctx), ControlsPage(ctx),
             ClipboardPage(ctx), TranslatePage(ctx), UsagePage(ctx), RecordPage(ctx), GridPage(ctx),
             FileStationPage(ctx), TaskPage(ctx)]

    def _apply_page_order():
        """PAGE_ORDER: 按功能中心保存的排序重排导航页面；新页面追加在末尾。"""
        order = cfg.get("island.page_order") or []
        if isinstance(order, list) and order:
            rank = {str(k): i for i, k in enumerate(order)}
            pages.sort(key=lambda p: rank.get(p.key, len(rank)))

    _apply_page_order()
    ctx.pages = {p.key: p for p in pages}
    P = ctx.pages

    def peak():
        try:
            return ctx.audio.peak()
        except Exception:  # noqa: BLE001
            return 0.0

    island = Island(pages, peak_fn=peak)

    def _apply_dev_effects():
        """T07_DEV_UNIFIED: 调试视觉效果（网格叠层、小形象边框）同时受 dev.enabled 控制；
        保留 dev.grid_on / dev.pet_border / dev.grid_step 偏好，不修改网格间距与任何布局尺寸。"""
        dev_on = bool(cfg.get("dev.enabled", False))
        step = int(cfg.get("dev.grid_step", 20))
        island.set_grid(bool(cfg.get("dev.grid_on", False)) and dev_on, step)
        try:
            P["home"].pet.update()
        except Exception:  # noqa: BLE001
            pass

    _apply_dev_effects()
    ctx.island = island
    harness = HarnessBridge(parent=app)
    compact = island.compact

    # ---------------- 截图 ----------------
    shot_state = {"busy": False, "overlay": None}
    def start_screenshot():
        if shot_state["busy"]:
            return
        shot_state["busy"] = True
        was_visible = island.isVisible()
        if was_visible:
            island.hide()

        def _capture():
            captured = capture_desktop()
            if captured is None:
                if was_visible:
                    island.show()
                    island.raise_()
                    island._kick()
                shot_state["busy"] = False
                return
            pix, geom = captured
            ov = ScreenshotOverlay(pix, geom)
            shot_state["overlay"] = ov

            def _done(action, detail):
                shot_state["busy"] = False
                shot_state["overlay"] = None
                if was_visible:
                    island.show()
                    island.raise_()
                    island._kick()
                if action == "copy":
                    try:
                        img = ov.result_image()
                        st_page = P.get("station")
                        if not img.isNull() and st_page is not None:
                            st_page.import_image(img, f"截图_{time.strftime('%Y%m%d_%H%M%S')}.png")
                    except Exception:  # noqa: BLE001
                        pass
                    island.activity({"glyph": G.SNIP, "title": "截图已复制并存至中转站"}, 2.4)
                elif action == "save":
                    island.activity({"glyph": G.SNIP, "title": "截图已保存",
                                     "sub": os.path.basename(detail)}, 2.4)
                QtCore.QTimer.singleShot(0, ov.deleteLater)

            ov.done.connect(_done)
            ov.show()
            ov.raise_()
            ov.activateWindow()
            ov.setFocus()

        QtCore.QTimer.singleShot(80, _capture)

    ctx.start_screenshot = start_screenshot

    # ---------------- 灵动球挂载（T05_BALL_SINGLE_SOURCE） ----------------
    # island.ball_mounted 是唯一已挂载有序列表；island.ball_available 仅作兼容镜像，
    # 所有添加/移除/排序/总开关/循环/配置同步都经由 _ball_commit/_ball_refresh_runtime。
    def ball_mounted_now():
        return normalize_ball_mounted(cfg.get("island.ball_mounted", []))

    def ball_available():
        """T05: 兼容字段读取值 = 已挂载列表的规范镜像，不再作为独立挂载状态。"""
        return ball_mounted_mirror(ball_mounted_now())

    def _ball_sync_panel():
        try:
            panel = settings_panel
        except (NameError, UnboundLocalError):
            return
        try:
            panel.sync_ball_ui()
        except Exception:  # noqa: BLE001
            pass

    def _ball_refresh_runtime():
        """单次运行态刷新：把当前挂载状态/当前功能/循环方式同步到收起态，并同步设置界面。"""
        compact.set_mounted(bool(cfg.get("island.ball_enabled", True)), ball_mounted_now(),
                            current_key=str(cfg.get("island.ball_current", "") or ""),
                            loop=bool(cfg.get("island.ball_loop", False)))
        cur = compact.current_func_id()
        if cur and cfg.get("island.ball_current") != cur:
            cfg.set("island.ball_current", cur, save=False)
        island._kick()
        island.update()
        _ball_sync_panel()

    def apply_ball_cfg() -> bool:
        """从配置同步运行态（启动/重载/预设导入）：规范化 mounted 并单次同步兼容字段；不再由 available 补齐挂载。
        返回是否成功；兼容字段同步写入失败时：set_many 已恢复内存/磁盘，运行态与设置界面回到持久化状态，并给出异常提示。"""
        mounted = ball_mounted_now()
        mirror = ball_mounted_mirror(mounted)
        cur_m = cfg.get("island.ball_mounted")
        cur_a = cfg.get("island.ball_available")
        updates = {}
        if not isinstance(cur_m, list) or cur_m != mounted:
            updates["island.ball_mounted"] = mounted
        if not isinstance(cur_a, list) or cur_a != mirror:
            updates["island.ball_available"] = mirror
        ok = True
        if updates:
            try:
                with cfg.auto_write():   # T07R2: 载入规范化/镜像补齐属于自动写入
                    cfg.set_many(updates, save=True)
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                ok = False
                try:
                    island.activity({"glyph": G.GEAR, "title": "挂载配置同步失败",
                                     "sub": str(exc)[:48]}, 4.0)
                except Exception:  # noqa: BLE001
                    pass
        _ball_refresh_runtime()
        return ok

    def _ball_commit(target_mounted, extra: dict | None = None) -> bool:
        """统一挂载写入入口：规范化→比较→单次批量持久化→一次运行态刷新；无变化不写盘。"""
        target = normalize_ball_mounted(target_mounted)
        mirror = ball_mounted_mirror(target)
        updates: dict = {}
        cur_m = cfg.get("island.ball_mounted")
        cur_a = cfg.get("island.ball_available")
        if not isinstance(cur_m, list) or cur_m != target:
            updates["island.ball_mounted"] = target
        if not isinstance(cur_a, list) or cur_a != mirror:
            updates["island.ball_available"] = mirror
        for key, value in (extra or {}).items():
            if cfg.get(key) != value:
                updates[key] = value
        if not updates:
            return False
        try:
            cfg.set_many(updates, save=True)
        except Exception:
            # T05_SAVE_ROLLBACK: 写盘失败时配置已恢复；同步运行态与设置界面回到持久化状态后再抛出
            _ball_refresh_runtime()
            raise
        apply_ball_cfg()
        return True

    def ball_add(fid):
        return _ball_commit(ball_add_mounted(ball_mounted_now(), fid))

    def ball_remove(fid):
        return _ball_commit(ball_remove_mounted(ball_mounted_now(), fid))

    def ball_move(index, delta):
        return _ball_commit(ball_move_mounted(ball_mounted_now(), index, delta))

    def ball_reorder(keys):
        return _ball_commit(ball_reorder_mounted(ball_mounted_now(), keys))

    def set_ball_mounted(lst):
        """兼容旧入口：直接设置已挂载列表（规范化、去重、最多 5 项），走统一写入。"""
        return _ball_commit(normalize_ball_mounted(lst))

    def set_ball_available(lst):
        """兼容旧入口：按旧允许集合语义转换为已挂载列表后走统一写入。"""
        return _ball_commit(ball_legacy_available_to_mounted(ball_mounted_now(), lst))

    def set_ball_enabled(on):
        on = bool(on)
        if bool(cfg.get("island.ball_enabled", True)) == on:
            return False
        try:
            cfg.set_many({"island.ball_enabled": on}, save=True)
        except Exception:
            _ball_refresh_runtime()
            raise
        apply_ball_cfg()
        return True

    def set_ball_loop(on):
        on = bool(on)
        if bool(cfg.get("island.ball_loop", False)) == on:
            return False
        try:
            cfg.set_many({"island.ball_loop": on}, save=True)
        except Exception:
            _ball_refresh_runtime()
            raise
        apply_ball_cfg()
        return True

    # ---------------- 开发者模式统一控制（T07_DEV_UNIFIED） ----------------
    def set_dev_mode(on):
        """切换开发者模式：持久化 + 记录用户主动开启；立即撤下/恢复调试视觉效果并同步设置面板。"""
        on = bool(on)
        cur = bool(cfg.get("dev.enabled", False))
        rec = bool(cfg.get("config_meta.dev_enabled_by_user", False))
        if cur != on or rec != on:
            cfg.set_dev_enabled(on)
        _apply_dev_effects()
        try:
            settings_panel.apply_dev_mode_state()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        return True

    # ---------------- 媒体 ----------------
    media_st = {"key": None, "lyr": None, "prev_view": None, "playing": False}
    back_timer = QtCore.QTimer(app, singleShot=True, interval=8000)

    def update_lyrics(m):
        k = ctx.lyrics.key(m) if m.get("title") else None
        if k != media_st["lyr"]:
            media_st["lyr"] = k
            compact.set_lyrics(None)
            P["home"].media.set_lyrics(None)
            P["music"].set_lyrics(None)
        if k:
            lyr = ctx.lyrics.get(m)
            if lyr is not None and compact.lyrics is not lyr:
                compact.set_lyrics(lyr)
            if lyr is not None:
                P["home"].media.set_lyrics(lyr)
                P["music"].set_lyrics(lyr)

    def on_lyrics_ready(k):
        if k == media_st["lyr"]:
            update_lyrics(compact.media)
            island._kick()
    ctx.lyrics.ready.connect(on_lyrics_ready)

    def back_to_view():
        # 暂停一段时间后回到原来的收起视图（时间天气 / 小形象）
        if not compact.playing() and media_st["prev_view"] and compact.view == "music":
            compact.set_view(media_st["prev_view"])
            island._kick()
        media_st["prev_view"] = None
    back_timer.timeout.connect(back_to_view)

    def on_media(m):
        compact.set_media(m)
        P["home"].media.set_media(m)
        P["music"].set_media(m)
        update_lyrics(m)
        playing = bool(m.get("playing") and m.get("title"))
        key = (m.get("app_id"), m.get("title"), m.get("artist"))
        if cfg.get("media.auto_show", True) and not compact.mount_active():
            if playing and (not media_st["playing"] or key != media_st["key"]):
                back_timer.stop()
                if compact.view in ("clock", "pet"):
                    media_st["prev_view"] = compact.view
                    compact.set_view("music")
            elif not playing and media_st["playing"] and media_st["prev_view"]:
                back_timer.start()
        media_st["playing"], media_st["key"] = playing, key
        island._kick()
    ctx.media.changed.connect(on_media)

    def on_cover(img):
        ctx.media_cover = img
        compact.set_cover(img)
        P["home"].media.set_cover(img)
        P["music"].set_cover(img)
        island._kick()
    ctx.media.cover_changed.connect(on_cover)

    # ---------------- 音量（外部改动也弹出提示，像手机一样） ----------------
    vol_state = {"init": True, "last": None}

    def on_volume(v, muted):
        P["ctl"].set_volume(v, muted)
        P["home"].set_muted(muted)
        key = (round(v, 3), muted)
        if vol_state["init"]:
            vol_state["init"] = False
        elif key != vol_state["last"] and not island.expanded:
            act = {"type": "volume", "glyph": G.MUTE if muted else G.VOLUME, "value": v, "muted": muted}
            if compact.activity and compact.activity.get("type") == "volume":
                compact.update_activity(**act, until=time.monotonic() + 1.8)
            else:
                island.activity(act, 1.8)
            island._kick()
        vol_state["last"] = key
    ctx.audio.volume_changed.connect(on_volume)
    compact.set_view(cfg.get("island.compact_view", "clock"))
    apply_ball_cfg()

    def on_wheel(d):
        if compact.mount_active():
            old_cur = compact.current_func_id()
            if compact.switch_mount(1 if d < 0 else -1):
                new_cur = compact.current_func_id()
                if new_cur and new_cur != old_cur:
                    try:
                        with cfg.auto_write():   # T07R2: 浏览时滚轮切换当前灵动球属于页面状态
                            cfg.set_many({"island.ball_current": new_cur}, save=True)
                    except Exception as exc:  # noqa: BLE001
                        traceback.print_exc()
                        _ball_refresh_runtime()
                        try:
                            island.activity({"glyph": G.GEAR, "title": "设置保存失败",
                                             "sub": str(exc)[:48]}, 4.0)
                        except Exception:  # noqa: BLE001
                            pass
                        return
                island._kick()
            return
        v = compact.cycle_view(d)
        with cfg.auto_write():   # T07R2: 滚轮切换收起态视图属于浏览态页面状态
            cfg.set("island.compact_view", v)
        island._kick()
    island.wheel_compact.connect(on_wheel)
    ctx.brightness.changed.connect(P["ctl"].set_brightness)
    ctx.radio.changed.connect(P["ctl"].set_radio)

    # ---------------- Clash ----------------
    clash_state = {"mode": None}

    def on_clash(d):
        P["ctl"].set_clash(d)
        m = d.get("mode")
        if d.get("ok") and clash_state["mode"] and m != clash_state["mode"] and not island.expanded:
            names = {"rule": "规则模式", "global": "全局模式", "direct": "直连模式"}
            island.activity({"glyph": G.GLOBE, "title": "Clash", "sub": names.get(m, m)}, 2.2)
        if d.get("ok"):
            clash_state["mode"] = m
    ctx.clash.updated.connect(on_clash)


    # ---------------- 消息提醒 ----------------
    def on_notified(n):
        kind = n.get("kind", "other")
        glyph = {"mail": G.MAIL, "qq": G.CHAT, "wechat": G.MESSAGE}.get(kind, G.BELL)
        sub = "新邮件" if kind == "mail" else (n.get("sender") or "新消息")
        compact.pet.react("surprise")
        P["home"].pet.face.react("surprise")
        island.activity({"glyph": glyph, "color": KIND_COLORS.get(kind, KIND_COLORS["other"]),
                         "title": n.get("name", kind), "sub": sub}, 4.0)
        if P["msg"].active:
            P["msg"].refresh()

    def on_counts(c):
        compact.badges = dict(c)
        island.nav.set_badge("msg", sum(c.values()))
        if P["msg"].active:
            P["msg"].refresh()
        island._kick()
    ctx.notify.notified.connect(on_notified)
    ctx.notify.counts_changed.connect(on_counts)
    island.flash.connect(ctx.notify.on_flash)
    ctx.mailcheck.new_mail.connect(lambda user, n: ctx.notify._emit(
        {"kind": "mail", "name": "邮件", "source": "imap", "time": time.time()}))

    # ---------------- 股票 ----------------
    ctx.stocks.updated.connect(P["stock"].set_data)

    def on_stock_alert(a):
        pct = a.get("pct") or 0
        col = theme.up() if pct > 0 else theme.down()
        island.activity({"glyph": G.STOCK, "color": col, "title": a.get("name", a.get("code", "")),
                         "sub": a.get("text", ""), "sub_color": col}, 5.0)
    ctx.stocks.alert.connect(on_stock_alert)

    # ---------------- 天气 ----------------
    def on_weather(d):
        P["weather"].set_data(d)
        if d.get("ok") or d.get("temp") is not None:
            g, fam = weather_glyph(d.get("icon"))
            compact.weather = (g, f"{round(d.get('temp', 0))}°", fam)
            compact.weather_desc = d.get("desc") or ""
            if d.get("icon"):
                compact.weather_icon = d.get("icon")
            city = d.get("name") or d.get("city")
            if city:
                compact.weather_city = city
            compact.wind_deg = d.get("wind_deg")
            compact.wind_level = beaufort(d.get("wind"))
        island._kick()
    ctx.weather.updated.connect(on_weather)

    # ---------------- 翻译 ----------------
    ctx.translate.finished.connect(ctx.actions.on_translated)
    ctx.translate.failed.connect(ctx.actions.on_trans_failed)

    # ---------------- 实时字幕：收起态显示最新一句 ----------------
    # 收起态两行显示：上面日语、下面中文；有人说话时优先显示，安静几秒后回到原视图（不打断音乐）
    sub_st = {"sid": None}

    def on_partial(jp):
        if jp:
            compact.set_sub(jp=jp)
            island._kick()

    def on_segment(sid, jp):
        if sid != sub_st["sid"]:
            sub_st["sid"] = sid
        compact.set_sub(jp=jp)
        island._kick()

    def on_zh(sid, zh):
        if zh:
            compact.set_sub(zh=zh)
            island._kick()

    def on_running(on):
        compact.set_sub_running(on)
        island._kick()
    ctx.live.partial.connect(on_partial)
    ctx.live.segment.connect(on_segment)
    ctx.live.live_zh.connect(on_zh)
    ctx.live.final_zh.connect(on_zh)
    ctx.live.running_changed.connect(on_running)
    island.play_pause_requested.connect(lambda: ctx.media.play_pause())
    ctx.learn.notice.connect(lambda t: island.activity({"glyph": _G().CHECK, "title": t}, 2.6))
    ctx.live.error.connect(lambda m: island.activity({"glyph": G.LIVE, "title": "实时字幕", "sub": m}, 4))

    # ---------------- 热键 ----------------
    def on_hotkey(name):
        if name == "toggle":
            island.toggle()
        elif name == "translate":
            ctx.actions.translate_clipboard()
        elif name == "clipboard":
            island.toggle("clip")
        elif name == "station":
            island.toggle("station")
        elif name == "screenshot":
            start_screenshot()
    island.hotkey.connect(on_hotkey)

    # ---------------- 菜单 / 托盘 ----------------
    def apply_pages():
        island.refresh_pages()
        if "stock" in island.nav.keys():
            ctx.stocks.start()
        else:
            ctx.stocks.stop()

    def set_page_enabled(key, enabled):
        key = str(key or "")
        # T04_HOME_ALWAYS: 主页始终显示，不接受隐藏；写入前始终剔除 home
        hidden = [k for k in (cfg.get("island.hidden_pages") or []) if k != "home"]
        if key != "home":
            if enabled:
                hidden = [k for k in hidden if k != key]
            elif key not in hidden:
                hidden.append(key)
        if hidden != list(cfg.get("island.hidden_pages") or []) or any(
                k == "home" for k in (cfg.get("island.hidden_pages") or [])):
            cfg.set("island.hidden_pages", hidden)
        if key == "stock":
            apply_pages()
        else:
            island.refresh_pages()

    def reorder_pages(keys):
        """PAGE_ORDER: 功能中心拖动排序后保存并即时更新导航栏。"""
        keys = [str(k) for k in (keys or [])]
        rank = {k: i for i, k in enumerate(keys)}
        pages.sort(key=lambda p: rank.get(p.key, len(rank)))
        cfg.set("island.page_order", [p.key for p in pages])
        island.refresh_pages()

    def _reload_fail_feedback(msg: str):
        sub = str(msg or "配置无效")
        for prefix in ("配置重载失败：", "配置重载失败:"):
            if sub.startswith(prefix):
                sub = sub[len(prefix):]
        try:
            island.activity({"glyph": G.GEAR, "title": "配置重载失败", "sub": _safe_error_text(sub, 48)}, 4.0)
        except Exception:  # noqa: BLE001
            pass

    def _ensure_playlist_folder(target: str):
        """T07R2_MUSIC_ROLLBACK: 以播放器实际加载目录为准同步音乐来源。

        实际目录与目标一致时不打断播放；不一致（如重载/回滚后配置值与实际播放器不同）时恢复加载。
        不使用“新旧配置值比较”，避免回滚时 A==A 而跳过已被加载成 B 的播放器恢复。
        """
        lp = ctx.local_player
        try:
            if lp.is_folder_loaded(target):
                return
        except Exception:  # noqa: BLE001
            pass
        lp.load_folder(str(target or ""))

    def _apply_runtime_from_cfg(prev_playlist: str | None = None):
        """T07_RELOAD: 将当前内存配置统一同步到灵动岛/页面/主题/主页/音乐来源/开发者调试效果等运行态（不写盘）。"""
        _apply_page_order()
        apply_pages()
        theme.set_mode(str(cfg.get("island.theme", "auto") or "auto"))
        island.set_island_style(str(cfg.get("island.style", "snap") or "snap"), save=False)
        island.set_expand_mode(str(cfg.get("island.expand_mode", "hover") or "hover"), save=False)
        island.set_passthrough(bool(cfg.get("island.passthrough", False)), save=False)
        island.set_capture_visible(not bool(cfg.get("island.exclude_from_capture", False)), save=False)
        island.set_always_on_top(bool(cfg.get("island.always_on_top", True)))
        island.set_expand_width(float(cfg.get("island.expand_width", 660)), save=False)
        cfg.clear_preview()   # 清除预览层记录（值与已加载配置一致，不写盘）
        island.set_corner_radius(float(cfg.get("island.corner_radius", 30)), save=False)
        island.set_center_locked(bool(cfg.get("island.center_locked", False)), save=False)
        try:
            compact.set_view(str(cfg.get("island.compact_view", "clock") or "clock"))
        except Exception:  # noqa: BLE001
            pass
        # T10R2: 同步收起态灵动球运行态（挂载/当前功能/循环/总开关）；回滚与重载都经过这里
        _ball_refresh_runtime()
        P["home"].build_launcher()
        P["home"].apply_home_cfg()
        island.register_hotkeys()
        try:
            ctx.weather.refresh()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        new_pl = str(cfg.get("media.playlist_dir", "") or "")
        _ensure_playlist_folder(new_pl)
        _apply_dev_effects()
        island._kick()
        island.update()
        for w in island.findChildren(QtWidgets.QWidget):
            w.update()

    def _restore_panel_best_effort(panel):
        """原地同步设置面板；失败时重建。返回设置界面是否确实恢复成功。"""
        if panel is not None:
            try:
                panel.sync_from_config()
                return True
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        try:
            newp = rebuild_settings_panel(force_rebuild=True)
            return newp is not None
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return False

    def reload_cfg():
        # T01_RELOAD_TX + T07_RELOAD: 校验/迁移失败或同步失败时保留上次有效配置与界面状态，不误报成功
        panel = settings_panel
        try:
            panel.prepare_for_reload()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        # T07R2_ROLLBACK: 在丢弃预览后快照持久化配置与预览记录，避免把临时预览值当成回滚目标
        prev_data = copy.deepcopy(cfg.data)
        prev_previews = copy.deepcopy(cfg._previews)
        prev_playlist = str(cfg.get("media.playlist_dir", "") or "")
        try:
            ok = cfg.load()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            ok = False
            cfg.load_error = f"配置重载失败：{exc}"
        if not ok:
            try:
                panel.sync_from_config()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                _restore_panel_best_effort(panel)
            _reload_fail_feedback(cfg.load_error or "配置无效")
            return False
        # T05_BALL_APPLY_GUARD: 先完成挂载兼容字段同步；失败回滚且不报告重载成功
        if not apply_ball_cfg():
            cfg.data = prev_data
            cfg._previews = prev_previews
            cfg.load_error = "配置重载失败：挂载兼容字段写入失败"
            _ball_refresh_runtime()
            _restore_panel_best_effort(panel)
            _reload_fail_feedback(cfg.load_error)
            return False

        def _fail(msg: str):
            cfg.data = prev_data
            cfg._previews = copy.deepcopy(prev_previews)
            cfg.load_error = msg
            try:
                _ball_refresh_runtime()
                _apply_runtime_from_cfg(prev_playlist)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            _restore_panel_best_effort(panel)
            _reload_fail_feedback(msg)
            return False

        try:
            _apply_runtime_from_cfg(prev_playlist)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return _fail("配置重载失败：运行态应用失败")
        try:
            panel.sync_from_config()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return _fail("配置重载失败：设置界面同步失败")
        # 所有必要同步完成后再显示成功提示
        island.activity({"glyph": G.CHECK, "title": "配置已重新加载"}, 1.8)
        return True

    def build_menu(menu: QtWidgets.QMenu):
        pm = menu.addMenu("显示页面")
        for page in pages:
            if page.key != "home":
                action = pm.addAction(page.title)
                action.setCheckable(True)
                action.setChecked(page.key in island.nav.keys())
                action.triggered.connect(lambda checked, k=page.key: set_page_enabled(k, checked))
        menu.addSeparator()
        menu.addAction("截图  Ctrl+Alt+A").triggered.connect(start_screenshot)
        menu.addAction("编辑配置 config.json").triggered.connect(lambda: os.startfile(str(CONFIG_PATH)))  # noqa: S606
        menu.addAction("重新加载配置").triggered.connect(reload_cfg)
        tm = menu.addMenu("主题")
        for mode, label in THEME_NAMES:
            a = tm.addAction(("✓  " if cfg.get("island.theme") == mode else "    ") + label)
            a.triggered.connect(lambda _=False, m=mode: (cfg.set("island.theme", m), theme.set_mode(m)))
        em = menu.addMenu("展开方式")
        for mode, label in (("hover", "长按展开"), ("always", "常驻展开"), ("never", "长关")):
            a = em.addAction(("✓  " if island.expand_mode() == mode else "    ") + label)
            a.triggered.connect(lambda _=False, m=mode: island.set_expand_mode(m))
        sm = menu.addMenu("灵动岛样式")
        for mode, label in (("snap", "吸附"), ("float", "悬浮"), ("strip", "极简细边")):
            a = sm.addAction(("✓  " if island.island_style() == mode else "    ") + label)
            a.triggered.connect(lambda _=False, m=mode: island.set_island_style(m))
        a = menu.addAction(("✓  " if island.passthrough() else "    ") + "可穿透")
        a.triggered.connect(lambda: island.set_passthrough(not island.passthrough()))
        a = menu.addAction(("✓  " if island.capture_visible() else "    ") + "参与截图")
        a.triggered.connect(lambda: island.set_capture_visible(not island.capture_visible()))
        a = menu.addAction(("✓  " if autostart_is_on() else "    ") + "开机自启")
        a.triggered.connect(lambda: _set_autostart_action(not autostart_is_on()))
        menu.addAction("打开数据目录").triggered.connect(lambda: os.startfile(str(DATA_DIR)))  # noqa: S606
        menu.addSeparator()
        menu.addAction("退出 灵动小鲸").triggered.connect(app.quit)

    def show_menu(pos):
        m = styled_menu(island)
        build_menu(m)
        island.locks.add("menu")
        m.aboutToHide.connect(lambda: island.locks.discard("menu"))
        m.popup(pos)
    island.menu_requested.connect(show_menu)
    # 导航：「主页」标签放在播放器封面正上方
    def nav_anchor():
        m = P["home"].media
        if m.width() < 10:
            return None
        g = m.mapToGlobal(QtCore.QPoint(m.width() // 2, 0))
        return island.nav.mapFromGlobal(g).x()
    island.nav.anchor_fn = None  # 液态玻璃：壁纸作背景，导航整排居中  # 整排居中：导航图标作为一组在正中均分，不再锚到播放器封面

    # 主页的「保持展开」「可穿透」按钮
    home = P["home"]
    MODE_UI = {"hover": (G.EYE, "长按展开"), "always": (G.PIN, "常驻展开"), "never": (G.EYE_OFF, "长关")}
    NEXT = {"hover": "always", "always": "never", "never": "hover"}
    # 按钮只在 常驻展开 ↔ 长按展开 之间切换；长关用双击灵动岛切换
    home.a_pin.clicked.connect(lambda: island.set_expand_mode("hover" if island.expand_mode() == "always" else "always"))
    home.a_pt.clicked.connect(lambda: island.set_passthrough(not island.passthrough()))

    def on_mode(mode):
        # 按钮只表示 常驻展开 / 长按展开；长关不在按钮上显示
        if mode == "never":
            mode = "hover"
        g, label = MODE_UI.get(mode, MODE_UI["hover"])
        home.a_pin.set_on(mode == "always", g, label)

    def on_pt(on):
        home.a_pt.set_on(on, None, "可穿透")
        if on:
            compact.set_view("pet")            # 穿透时直接显示小形象
            island._kick()
    island.mode_changed.connect(on_mode)
    island.passthrough_changed.connect(on_pt)
    on_mode(island.expand_mode())
    home.a_pt.set_on(island.passthrough(), None, "可穿透")
    if island.passthrough():
        compact.set_view("pet")
    def debug_info():
        try:
            return (f"{island.width()} × {island.height()}  ·  {island.nav.current()}  ·  "
                    f"{cfg.get('island.theme', 'auto')}  ·  "
                    f"{'录制中' if ctx.recorder.running else '空闲'}")
        except Exception:
            return "读取失败"

    def restart_app():
        import subprocess
        _exe, _script = sys.executable, str(ROOT / "run.pyw")
        def _do():
            try:
                subprocess.Popen([_exe, "-B", _script], cwd=str(ROOT),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except Exception:
                pass
            QtWidgets.QApplication.instance().quit()
        QtCore.QTimer.singleShot(180, _do)

    def install_update(installer_path: str, tag: str = ""):
        """UPDATE_INSTALL: 启动后台安装助手（等待本进程退出后静默覆盖安装并重启新版本）。

        RC01: 本回调包含官方 Release 独立校验（最长 12 秒网络超时）、确认副本复制与实时 SHA-256，
        必须在后台线程调用；退出应用与界面状态由设置面板在主线程收到结果后处理，避免阻塞灵动岛主线程。
        """
        try:
            from .core import updater
            ok, msg = updater.launch_installer(installer_path, tag=tag)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            ok, msg = False, f"无法启动安装程序：{e}"
        return ok, msg

    reset_dialog_ref = [None]

    def reset_config():
        """SETTING_RESET: 恢复全部默认设置（含重新触发首次引导），确认后重启程序。

        RERUN_CONFIRM_NONBLOCK: 自绘置顶非阻塞确认弹窗，避免原生模态框被置顶面板遮挡造成卡死。
        """
        from .ui.confirm import ConfirmDialog
        prev = reset_dialog_ref[0]
        if prev is not None:
            try:
                prev.close()
            except RuntimeError:
                pass
        text = ("将把 config.json 恢复为全部默认设置（主题、外观、快捷键、功能开关等），"
                "并重新进入首次启动引导。\n\ndata/ 中的任务、剪贴板、录制等用户数据不会被删除。")
        dlg = ConfirmDialog(settings_panel, "恢复默认设置", text,
                            confirm_text="恢复默认并重启", cancel_text="取消")

        def _do_reset_restart():
            try:
                cfg.reset_defaults()
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                island.activity({"glyph": G.GEAR, "title": "恢复默认设置失败",
                                 "sub": _safe_error_text(str(exc), 48)}, 4.0)
                return
            restart_app()

        def _yes():
            if cfg.corrupt_protected:
                # T07R2_CORRUPT_GUARD: 配置文件读取异常时先走“创建新配置”确认（先保留损坏原文件备份）
                _request_corrupt_confirm(pending=_do_reset_restart)
                return
            _do_reset_restart()

        def _closed():
            if reset_dialog_ref[0] is dlg:
                reset_dialog_ref[0] = None

        dlg.confirmed.connect(_yes)
        dlg.closed.connect(_closed)
        reset_dialog_ref[0] = dlg
        dlg.show_centered()

    def get_onboarding_status() -> str:
        """T08_DEV_STATUS: 开发者入口显示的当前首次引导状态（不再用版本号变化判定需要重新引导）。"""
        st = cfg.onboarding_state()
        ob = cfg.get("onboarding")
        ob = ob if isinstance(ob, dict) else {}
        ver = str(ob.get("version") or "").strip()
        at = str(ob.get("completed_at") or "").strip()
        aux = []
        if ver:
            aux.append(f"v{ver}")
        if at:
            aux.append(at)
        suffix = ("（上次完成：" + " · ".join(aux) + "）") if aux else ""
        if st == "error":
            return "配置读取异常，暂缓自动引导"
        if st == "skipped":
            return "已跳过首次使用引导" + suffix
        if st == "completed":
            return "已完成首次使用引导" + suffix
        if st == "legacy":
            return "已有使用记录"
        return "尚未完成首次使用引导"

    from .ui.settings import SettingsPanel
    ctx.preset_status = None

    def discard_previews():
        """T03_PREVIEW_LAYER: 丢弃所有未保存的预览值，并把运行时临时效果恢复到持久化配置。"""
        cfg.clear_preview()
        try:
            island.set_expand_width(float(cfg.get("island.expand_width", 660)), save=False)
            cfg.clear_preview()
            island.set_corner_radius(float(cfg.get("island.corner_radius", 30)), save=False)
            island._kick()
            island.update()
            for w in island.findChildren(QtWidgets.QWidget):
                w.update()
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    def notify_save_error(msg):
        try:
            island.activity({"glyph": G.GEAR, "title": "设置保存失败",
                             "sub": str(msg)[:48]}, 4.0)
        except Exception:  # noqa: BLE001
            pass

    def notify_update_error(msg):
        """T11: 更新状态写入失败等更新异常明确提示（不静默）。"""
        try:
            island.activity({"glyph": G.GEAR, "title": "更新状态保存失败",
                             "sub": str(msg)[:48]}, 4.2)
        except Exception:  # noqa: BLE001
            pass

    # ---------------- T07R2_CORRUPT_GUARD: 损坏配置保护与“创建新配置”确认 ----------------
    corrupt_guard = {"dialog": None, "scheduled": False, "pending": None}

    def _resolve_corrupt_dialog(create: bool):
        pending = corrupt_guard.get("pending")
        corrupt_guard["pending"] = None
        panel = settings_panel
        if create:
            ok, msg = cfg.confirm_new_config()
            if not ok:
                cfg.cancel_protected_changes()
                try:
                    discard_previews()
                    _ball_refresh_runtime()
                    _apply_runtime_from_cfg()
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
                _restore_panel_best_effort(panel)
                try:
                    island.activity({"glyph": G.GEAR, "title": "创建新配置失败",
                                     "sub": _safe_error_text(msg, 48)}, 4.5)
                except Exception:  # noqa: BLE001
                    pass
                return
            try:
                _ball_refresh_runtime()
                _apply_runtime_from_cfg()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            _restore_panel_best_effort(panel)
            try:
                if str(getattr(cfg, "corrupt_backup", "") or ""):
                    island.activity({"glyph": G.CHECK, "title": "已创建新的配置文件",
                                     "sub": "原配置文件已保留备份"}, 3.0)
                else:
                    island.activity({"glyph": G.CHECK, "title": "已创建新的配置文件"}, 3.0)
            except Exception:  # noqa: BLE001
                pass
            if callable(pending):
                try:
                    pending()
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            return
        cfg.cancel_protected_changes()
        try:
            discard_previews()
            _ball_refresh_runtime()
            _apply_runtime_from_cfg()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        _restore_panel_best_effort(panel)
        try:
            island.activity({"glyph": G.GEAR, "title": "已取消创建新配置", "sub": "原配置文件保持不变"}, 3.0)
        except Exception:  # noqa: BLE001
            pass

    def _show_corrupt_dialog():
        corrupt_guard["scheduled"] = False
        if corrupt_guard["dialog"] is not None or not cfg.corrupt_protected:
            return
        from .ui.confirm import ConfirmDialog
        backup_ok = cfg.verify_or_repair_corrupt_backup()
        if backup_ok:
            text = "原配置文件无法正常读取，已保留备份。\n是否使用当前设置创建新的配置文件？"
        else:
            text = "原配置文件无法正常读取，未能保留备份。\n是否使用当前设置创建新的配置文件？"
        try:
            anchor = settings_panel if settings_panel.isVisible() else island
        except Exception:  # noqa: BLE001
            anchor = island
        dlg = ConfirmDialog(anchor, "配置文件异常", text, confirm_text="创建新配置", cancel_text="取消")

        def _confirmed():
            corrupt_guard["dialog"] = None
            _resolve_corrupt_dialog(True)

        def _cancelled():
            corrupt_guard["dialog"] = None
            _resolve_corrupt_dialog(False)

        dlg.confirmed.connect(_confirmed)
        dlg.cancelled.connect(_cancelled)
        corrupt_guard["dialog"] = dlg
        dlg.show_centered()

    def _request_corrupt_confirm(pending=None):
        if pending is not None:
            corrupt_guard["pending"] = pending
        if not cfg.corrupt_protected:
            return
        if corrupt_guard["dialog"] is not None or corrupt_guard["scheduled"]:
            return
        corrupt_guard["scheduled"] = True
        QtCore.QTimer.singleShot(0, _show_corrupt_dialog)

    def _on_cfg_write_blocked(op=None):
        # Config 在保护状态下暂存了用户主动修改（内存已更新、未写盘）：延迟弹出一次确认（同一次修改不重复弹窗）
        _request_corrupt_confirm(None)

    cfg.on_write_blocked = _on_cfg_write_blocked

    def _save_win_pos(v):
        # T07R2_CORRUPT_GUARD: 窗口位置属于后台自动写入
        with cfg.auto_write():
            cfg.set("settings.win_pos", list(v) if v is not None else None)

    def _set_autostart_action(on: bool) -> bool:
        """T08R2/R3: 行为设置/托盘修改开机自启：失败时提示并把开关同步回真实注册表状态（未知不显示为开启）。"""
        ok, msg = apply_autostart(bool(on))
        actual = bool(autostart_is_on())
        try:
            sp = settings_panel
            t = getattr(sp, "t_auto", None)
            if t is not None and bool(getattr(t, "on", None)) != actual:
                t.set_on(actual, animate=False)
        except Exception:  # noqa: BLE001
            pass
        if not ok:
            try:
                island.activity({"glyph": G.GEAR, "title": "开机自启设置失败",
                                 "sub": _safe_error_text(msg or "无法修改开机自启设置", 48)}, 4.2)
            except Exception:  # noqa: BLE001
                pass
        return bool(ok)

    settings_cb = {
        "get_theme": lambda: cfg.get("island.theme", "auto"),
        "theme": lambda m: (cfg.set("island.theme", m), theme.set_mode(m)),
        "get_expand_mode": lambda: island.expand_mode(),
        "expand_mode": lambda m: island.set_expand_mode(m),
        "get_style": lambda: island.island_style(),
        "style": lambda s: island.set_island_style(s),
        "get_corner_radius": lambda: island.corner_radius(),
        "preview_corner_radius": lambda r: island.set_corner_radius(r, save=False),
        "corner_radius": lambda r: island.set_corner_radius(r, save=True),
        "get_card_n": lambda: float(cfg.get("ui.card_squircle_n", 3.5)),
        "preview_card_n": lambda v: set_ui_param("card_squircle_n", v, save=False),
        "card_n": lambda v: set_ui_param("card_squircle_n", v, save=True),
        "get_ui_param": lambda key, default: float(cfg.get(f"ui.{key}", default)),
        "preview_ui_param": lambda key, v: set_ui_param(key, v, save=False),
        "ui_param": lambda key, v: set_ui_param(key, v, save=True),
        "get_expand_width": lambda: island.expand_width(),
        "preview_expand_width": lambda w: island.set_expand_width(w, save=False),
        "expand_width": lambda w: island.set_expand_width(w, save=True),
        "get_pages": lambda: [(p.key, p.title) for p in pages],
        "is_page_on": lambda k: k in island.nav.keys(),
        "page": lambda k, on: set_page_enabled(k, on),
        "reorder_pages": reorder_pages,
        "get_passthrough": lambda: island.passthrough(),
        "passthrough": lambda on: island.set_passthrough(on),
        "get_capture": lambda: island.capture_visible(),
        "capture": lambda on: island.set_capture_visible(on),
        "get_autostart": autostart_is_on,
        "get_center": lambda: bool(cfg.get("island.center_locked", False)),
        "center": lambda on: island.set_center_locked(on),
        "get_remember_pos": lambda: bool(cfg.get("settings.remember_pos", False)),
        "remember_pos": lambda on: cfg.set("settings.remember_pos", bool(on)),
        "get_win_pos": lambda: cfg.get("settings.win_pos"),
        "win_pos": _save_win_pos,
        "get_always_on_top": lambda: bool(island.windowFlags() & QtCore.Qt.WindowType.WindowStaysOnTopHint),
        "always_on_top": lambda on: (cfg.set("island.always_on_top", on), island.set_always_on_top(on)),
        "autostart": _set_autostart_action,
        "show_onboarding": lambda: show_onboarding(True, manual=True),
        "rerun_onboarding": lambda: rerun_onboarding(),
        "get_onboarding_status": lambda: get_onboarding_status(),
        "reset_config": reset_config,
        "edit_config": lambda: os.startfile(str(CONFIG_PATH)),  # noqa: S606
        "reload": reload_cfg,
        "data_dir": lambda: os.startfile(str(DATA_DIR)),  # noqa: S606
        "get_bridge_online": lambda: harness.online,
        "get_playlist_dir": lambda: cfg.get("media.playlist_dir", ""),
        "set_playlist_dir": lambda p: (cfg.set("media.playlist_dir", p), ctx.local_player.load_folder(p)),
        "get_dev_enabled": lambda: bool(cfg.get("dev.enabled", False)),
        "dev_enabled": set_dev_mode,  # T07_DEV_UNIFIED: 持久化主动开启记录 + 统一调试效果控制
        "get_debug_info": lambda: debug_info(),
        "open_log": lambda: os.startfile(str(DATA_DIR / "wisland.log")),
        "restart": restart_app,
        "install_update": install_update,
        "get_grid_on": lambda: bool(cfg.get("dev.grid_on", False)),
        "get_pet_border": lambda: bool(cfg.get("dev.pet_border", True)),
        "pet_border": lambda on: (cfg.set("dev.pet_border", bool(on)), _apply_dev_effects()),
        "grid_on": lambda on: (cfg.set("dev.grid_on", bool(on)), _apply_dev_effects()),
        "get_station_action": lambda: station_drag_action(),
        "station_action": lambda a: cfg.set("station.drag_action", "move" if a == "move" else "copy"),
        "get_ball_enabled": lambda: bool(cfg.get("island.ball_enabled", True)),
        "ball_enabled": set_ball_enabled,
        "get_ball_loop": lambda: bool(cfg.get("island.ball_loop", False)),
        "ball_loop": set_ball_loop,
        "get_clock_seconds": lambda: bool(cfg.get("island.clock_seconds", True)),
        "clock_seconds": lambda on: (cfg.set("island.clock_seconds", bool(on)),
                                     island._kick(), island.update()),
        "get_clock_center": lambda: bool(cfg.get("island.clock_center", False)),
        "clock_center": lambda on: (cfg.set("island.clock_center", bool(on)),
                                    island._kick(), island.update()),
        "get_clock_ball": lambda: str(cfg.get("island.clock_ball_style", "digits") or "digits"),
        "clock_ball": lambda s: (cfg.set("island.clock_ball_style", s if s in CLOCK_BALL_IDS else "digits"),
                                 island._kick(), island.update()),
        "get_clock_ampm": lambda: bool(cfg.get("island.clock_ampm", False)),
        "clock_ampm": lambda on: (cfg.set("island.clock_ampm", bool(on)),
                                  island._kick(), island.update()),
        "get_weather_items": lambda: [k for k in WEATHER_ITEM_IDS
                                      if k in (cfg.get("island.weather_items", WEATHER_DEFAULT_ITEMS) or [])],
        "weather_items": lambda lst: (cfg.set("island.weather_items",
                                              [k for k in WEATHER_ITEM_IDS if k in (lst or [])]),
                                      island._kick(), island.update()),
        "get_weather_ball": lambda: str(cfg.get("island.weather_ball_item", "temp") or "temp"),
        "weather_ball": lambda s: (cfg.set("island.weather_ball_item", "wind" if s == "wind" else "temp"),
                                   island._kick(), island.update()),
        "get_ball_mounted": ball_mounted_now,
        "ball_mounted": set_ball_mounted,
        "ball_add": ball_add,
        "ball_remove": ball_remove,
        "ball_move": ball_move,
        "ball_reorder": ball_reorder,
        "get_ball_available": ball_available,
        "ball_available": set_ball_available,
        "get_home_opt": lambda k: bool(cfg.get(f"home.{k}", True)),
        "set_home_opt": lambda k, on: (cfg.set(f"home.{k}", bool(on)), P["home"].apply_home_cfg()),
        "get_grid_step": lambda: int(cfg.get("dev.grid_step", 20)),
        "grid_step": lambda v: (cfg.set("dev.grid_step", int(v)), _apply_dev_effects()),
        "export_settings_preset": lambda path: export_settings_preset(path),
        "import_settings_preset": lambda path: import_settings_preset(path),
        "get_preset_status": lambda: ctx.preset_status,
        "set_preset_status": lambda ok, msg: setattr(ctx, "preset_status", (bool(ok), str(msg))),
        "discard_previews": discard_previews,
        "notify_save_error": notify_save_error,
        "notify_update_error": notify_update_error,
        "get_update_session": lambda: ctx.update_session,
        "get_update_env": lambda: ctx.update_env,
    }
    settings_panel = SettingsPanel(settings_cb)

    def set_ui_param(key: str, v, save: bool):
        val = round(float(v), 3)
        if save:
            cfg.set(f"ui.{key}", val, save=True)
        else:
            cfg.set_preview(f"ui.{key}", val)
        island.update()
        for w in island.findChildren(QtWidgets.QWidget):
            w.update()

    island.set_always_on_top(cfg.get("island.always_on_top", True))
    island.nav.add_right_button(G.GEAR, "设置", lambda: settings_panel.toggle(island.nav))
    island.settings_panel = settings_panel
    harness.status_changed.connect(lambda s: settings_panel.set_bridge_status(s["online"]))

    # ---------------- 设置预设 JSON 导入 / 导出（PRESET_IMPORT_EXPORT） ----------------
    def rebuild_settings_panel(force_rebuild: bool = False):
        """T07_PANEL_SYNC: 优先原地同步现有设置面板控件（不销毁重建）；仅在同步失败时重建并保留用户操作状态。"""
        nonlocal settings_panel
        old = settings_panel
        if not force_rebuild:
            try:
                old.sync_from_config()
                try:
                    old.set_bridge_status(harness.online)
                except Exception:  # noqa: BLE001
                    pass
                return old
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        try:
            old_state = old.export_panel_state()
            was_visible = old.isVisible()
            old_opacity = old.windowOpacity()
            old_pos = old.pos()
        except RuntimeError:
            old_state = {}
            was_visible, old_opacity, old_pos = False, 1.0, None
        new = SettingsPanel(settings_cb)
        settings_panel = new
        island.settings_panel = new
        try:
            new.set_bridge_status(harness.online)
        except Exception:  # noqa: BLE001
            pass
        # 先恢复窗口可见状态/位置（showEvent 会重置折叠与滚动，状态恢复放在 show 之后）
        if was_visible:
            try:
                new.setWindowOpacity(old_opacity)
                if old_pos is not None:
                    new.move(old_pos)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            new.show()
            new.raise_()
        # 恢复上次有效路由（不可访问/开发者关闭时回落系统）
        old_route = str(old_state.get("route") or "") if isinstance(old_state, dict) else ""
        target = None
        if old_route:
            try:
                target, _anchor, _show_back = new.resolve_route(old_route)
            except Exception:  # noqa: BLE001
                target = None
        if target is None:
            target = "system"
        try:
            new.open_route(target)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        # 在 show/open_route 之后恢复折叠状态、滚动位置与报告草稿
        try:
            new.restore_panel_state(old_state)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            old.hide()
            old.deleteLater()
        except Exception:  # noqa: BLE001
            pass
        return new

    def apply_preset_runtime():
        """把导入后的配置同步应用到正在运行的界面与灵动岛（统一走 reload_cfg + 原地控件同步）。"""
        try:
            return bool(reload_cfg())
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return False

    def export_settings_preset(path: str):
        import json
        from pathlib import Path as _Path
        from .core.preset import export_preset
        try:
            data = export_preset(cfg)
            p = _Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(p.suffix + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, p)
        except Exception as exc:  # noqa: BLE001
            ctx.preset_status = (False, f"导出失败：{_safe_error_text(str(exc), 60)}")
            return ctx.preset_status
        ctx.preset_status = (True, f"导出成功：已导出 {len(data['items'])} 项设置")
        return ctx.preset_status

    def _import_backup_usable(backup_path) -> bool:
        """T10R2: 仅当导入前备份文件确实存在且可解析为有效配置对象时，才允许提示“已保留备份”。"""
        try:
            if not backup_path:
                return False
            import json as _json
            from pathlib import Path as _BP
            bp = _BP(str(backup_path))
            if not bp.is_file():
                return False
            data = _json.loads(bp.read_text(encoding="utf-8"))
            return isinstance(data, dict) and bool(data)
        except Exception:  # noqa: BLE001
            return False

    def _restore_import_snapshot(prev_data: dict, prev_previews: dict, backup_path=None):
        """T10R2: 导入失败回滚并分别返回内存/磁盘/运行态/设置界面的真实恢复结果。"""
        res = {"mem": False, "disk": False, "runtime": False, "panel": False}
        try:
            cfg.data = copy.deepcopy(prev_data)
            cfg._previews = copy.deepcopy(prev_previews)
            cfg.load_error = ""
            cfg.load_error_kind = ""
            res["mem"] = True
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        if res["mem"]:
            try:
                cfg._write_json_atomic(cfg._persisted_snapshot())
                res["disk"] = True
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            try:
                _apply_runtime_from_cfg()
                res["runtime"] = True
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        try:
            res["panel"] = bool(_restore_panel_best_effort(settings_panel))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            res["panel"] = False
        backup_ok = _import_backup_usable(backup_path) if backup_path else False
        return res, backup_ok

    def _restore_import_message(res: dict, backup_ok: bool) -> str:
        """T10R2: 按真实恢复结果生成准确、简短的失败提示，不掩盖不完整恢复。"""
        if not (res.get("mem") and res.get("disk")):
            if backup_ok:
                return "导入失败，配置恢复失败，已保留备份。"
            return "导入失败，配置恢复失败；未能确认有效备份，请检查磁盘权限或重新打开软件。"
        if res.get("runtime") and res.get("panel"):
            return "导入失败，已恢复原有设置。"
        if not res.get("panel"):
            if not res.get("runtime"):
                return "原有设置已恢复，但部分运行状态未完全恢复，请重新打开设置或重启软件。"
            return "原有设置已恢复，请重新打开设置。"
        return "原有设置已恢复，但部分运行状态未完全恢复，请重启软件。"

    def import_settings_preset(path: str):
        from pathlib import Path as _Path
        from .core.preset import apply_preset, parse_preset_text
        if cfg.corrupt_protected:
            # T07R2_CORRUPT_GUARD: 不直接覆盖损坏原文件；先确认创建新配置，确认后自动继续导入
            ctx.preset_status = (False, "配置文件读取异常：已保留原文件；确认创建新配置后会自动继续导入预设")
            _request_corrupt_confirm(pending=lambda p=str(path): import_settings_preset(p))
            return ctx.preset_status
        try:
            p = _Path(path)
            text = p.read_text(encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001
            ctx.preset_status = (False, f"导入失败：无法读取预设文件（{_safe_error_text(str(exc), 40)}）")
            return ctx.preset_status
        result, _raw = parse_preset_text(text)
        if not result.ok:
            errs = [_safe_error_text(e, 80) for e in result.errors]
            msg = "导入失败：" + "；".join(errs[:4])
            if len(errs) > 4:
                msg += f"（另有 {len(errs) - 4} 项错误）"
            ctx.preset_status = (False, msg)
            return ctx.preset_status
        prev_data = copy.deepcopy(cfg.data)
        prev_previews = copy.deepcopy(cfg._previews)
        try:
            report, backup_path = apply_preset(cfg, result, DATA_DIR / "config_backups")
        except Exception as exc:  # noqa: BLE001
            ctx.preset_status = (False, f"导入失败：{_safe_error_text(str(exc), 80)}；现有配置未被破坏")
            return ctx.preset_status
        runtime_ok = apply_preset_runtime()
        if not runtime_ok:
            # T10R2: 运行态/设置界面同步失败 → 回滚并核对每类恢复结果，不完整时不得提示已恢复
            rb_res, backup_ok = _restore_import_snapshot(prev_data, prev_previews, backup_path)
            if not rb_res.get("panel"):
                try:
                    newp = rebuild_settings_panel(force_rebuild=True)
                    if newp is not None:
                        rb_res["panel"] = True
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            msg = _restore_import_message(rb_res, backup_ok)
            ctx.preset_status = (False, msg)
            if rb_res.get("panel"):
                try:
                    rebuild_settings_panel()
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            else:
                try:
                    island.activity({"glyph": G.GEAR, "title": "导入失败",
                                     "sub": _safe_error_text(msg, 48)}, 4.0)
                except Exception:  # noqa: BLE001
                    pass
            return ctx.preset_status
        lines = [f"导入成功：已应用 {report['applied']} 项设置，已忽略 {report.get('ignored', 0)} 项"
                 f"（缺省补齐 {report['defaults_filled']} 项）"]
        if report["unknown"]:
            lines.append(f"未知配置项 {report['unknown']} 个已保留记录（preset_import.unknown）")
        for w in report["warnings"][:3]:
            lines.append("· " + w)
        if len(report["warnings"]) > 3:
            lines.append(f"· 另有 {len(report['warnings']) - 3} 条提示")
        ctx.preset_status = (True, "\n".join(lines))
        try:
            rebuild_settings_panel()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            island.activity({"glyph": G.CHECK, "title": "已应用设置预设", "sub": f"{report['applied']} 项设置"}, 3.0)
        except Exception:  # noqa: BLE001
            pass
        return ctx.preset_status

    # ---------------- 首次启动引导（ONBOARDING） ----------------
    onboarding_wizard = None

    def _manual_onboarding_cancel():
        """T08_MANUAL_VIEW: 手动查看取消/跳过时恢复进入前的运行态（不写配置，不改完成记录）。"""
        try:
            theme.set_mode(str(cfg.get("island.theme", "auto") or "auto"))
        except Exception:  # noqa: BLE001
            pass
        try:
            settings_panel.sync_from_config()
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    def apply_onboarding(values: dict, skipped: bool):
        """保存引导选择 / 跳过状态并即时应用到运行中的界面；返回 False 表示保存失败（不误报成功）。"""
        from .ui.onboarding import STYLE_ORDER as _SO, EXPAND_ORDER as _EO
        old_data = copy.deepcopy(cfg.data)
        old_previews = copy.deepcopy(cfg._previews)
        try:
            if cfg.corrupt_protected:
                # T07R2_CORRUPT_GUARD: 保护状态下先记录回滚快照；保存只暂存内存，等待“创建新配置”确认
                cfg._capture_protected_snapshot()
            cfg.clear_preview()   # 临时预览值不写入引导完成后的持久化配置
            if skipped:
                cfg.finish_onboarding(None, skipped=True)
            else:
                for key, value in (values or {}).items():
                    if key == "autostart":
                        continue
                    cfg.set(key, value, save=False)
                cfg.finish_onboarding(None, skipped=False)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            if not cfg.corrupt_protected:
                cfg.data = old_data
                cfg._previews = old_previews
            try:
                theme.set_mode(str(cfg.get("island.theme", "auto") or "auto"))
            except Exception:  # noqa: BLE001
                pass
            try:
                island.activity({"glyph": G.GEAR, "title": "引导状态保存失败",
                                 "sub": _safe_error_text(str(exc), 48)}, 4.0)
            except Exception:  # noqa: BLE001
                pass
            return False
        if skipped:
            # 跳过：不应用尚未确认的预览设置，恢复进入前的主题
            try:
                theme.set_mode(str(cfg.get("island.theme", "auto") or "auto"))
            except Exception:  # noqa: BLE001
                pass
            return True
        try:
            theme.set_mode(str(cfg.get("island.theme", "auto") or "auto"))
        except Exception:  # noqa: BLE001
            pass
        try:
            island.set_island_style(str(cfg.get("island.style", "snap") or "snap"), save=False)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            island.set_expand_mode(str(cfg.get("island.expand_mode", "hover") or "hover"), save=False)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        auto_err = ""
        if "autostart" in (values or {}):
            # T08R2_AUTOSTART: 失败不静默忽略；其他引导设置与完成状态已保存，不因自启失败重跑引导
            ok_auto, auto_msg = apply_autostart(bool(values["autostart"]))
            if not ok_auto:
                auto_err = auto_msg or "无法修改开机自启设置"
        actual_auto = bool(autostart_is_on())
        try:
            sp = settings_panel
            cur = str(cfg.get("island.theme", "auto") or "auto")
            from .ui.onboarding import THEME_ORDER as _TO
            sp.theme_picker.current = cur if cur in _TO else "auto"
            sp.theme_picker.update()
            cur_style = str(cfg.get("island.style", "snap") or "snap")
            sp.style_seg.set_index(_SO.index(cur_style) if cur_style in _SO else 0, emit=False)
            cur_exp = str(cfg.get("island.expand_mode", "hover") or "hover")
            sp.expand_seg.set_index(_EO.index(cur_exp) if cur_exp in _EO else 0, emit=False)
            t_auto = getattr(sp, "t_auto", None)
            if t_auto is not None and "autostart" in (values or {}):
                t_auto.set_on(actual_auto, animate=False)
        except Exception:  # noqa: BLE001
            pass
        if auto_err:
            try:
                island.activity({"glyph": G.GEAR, "title": "开机自启设置失败",
                                 "sub": _safe_error_text(auto_err, 48)}, 4.4)
            except Exception:  # noqa: BLE001
                pass
        island._kick()
        island.update()
        return True

    def show_onboarding(force: bool = False, manual: bool = False):
        """T08: force=False 自动首次引导；manual=True 手动查看（不重置状态，取消/跳过后恢复原状）。"""
        nonlocal onboarding_wizard
        if manual:
            force = True
        if not force and not cfg.needs_onboarding():
            return
        if onboarding_wizard is not None:
            try:
                if onboarding_wizard.isVisible():
                    onboarding_wizard.raise_()
                    onboarding_wizard.activateWindow()
                return   # T08: 已有引导窗口（含正在关闭）时不重复创建
            except RuntimeError:
                onboarding_wizard = None
        if force:
            try:
                settings_panel.fade_out()
            except Exception:  # noqa: BLE001
                pass
        else:
            # 首次自动引导：释放启动展开的置顶锁定并收起灵动岛，避免遮挡向导
            try:
                island.locks.discard("pin")
                if island.expanded:
                    island.collapse()
            except Exception:  # noqa: BLE001
                pass
        from .ui.onboarding import OnboardingWizard
        try:
            if manual:
                w = OnboardingWizard(cfg, apply_onboarding, autostart_is_on,
                                     manual=True, cancel_cb=_manual_onboarding_cancel)
            else:
                w = OnboardingWizard(cfg, apply_onboarding, autostart_is_on)
        except Exception as exc:  # noqa: BLE001
            # ONBOARDING_ERROR_GUARD: 初始化失败时记录日志并保持主界面可用，不阻塞事件循环
            traceback.print_exc()
            try:
                with open(DATA_DIR / "wisland.log", "a", encoding="utf-8") as fh:
                    fh.write(f"[onboarding] 引导界面初始化失败：{exc!r}\n{traceback.format_exc()}\n")
            except OSError:
                pass
            try:
                island.activity({"glyph": G.GEAR, "title": "引导界面启动失败", "sub": str(exc)[:40]}, 4.0)
            except Exception:  # noqa: BLE001
                pass
            return
        onboarding_wizard = w

        def _closed():
            nonlocal onboarding_wizard
            onboarding_wizard = None

        w.closed.connect(_closed)
        w.show()
        w.raise_()
        w.activateWindow()
        ctx.show_onboarding = show_onboarding

    ctx.show_onboarding = show_onboarding

    def rerun_onboarding():
        """DEV_RERUN_ONBOARDING: 仅重置引导状态（不清空其他配置）并重开引导；与“恢复全部默认设置”区分。"""
        if cfg.corrupt_protected:
            _request_corrupt_confirm(pending=rerun_onboarding)
            return
        old_data = copy.deepcopy(cfg.data)
        try:
            for key, val in (("onboarding.completed", False), ("onboarding.skipped", False),
                             ("onboarding.version", ""), ("onboarding.completed_at", ""),
                             ("onboarding.legacy_record", False)):
                cfg.set(key, val, save=False)
            cfg.save()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            cfg.data = old_data
            try:
                island.activity({"glyph": G.GEAR, "title": "重跑引导失败",
                                 "sub": _safe_error_text(str(exc), 48)}, 4.0)
            except Exception:  # noqa: BLE001
                pass
            return
        show_onboarding(True)

    tray = QtWidgets.QSystemTrayIcon(app_icon, app)
    tray.setToolTip("灵动小鲸 灵动岛")
    tmenu = QtWidgets.QMenu(island)
    def foreground_island():
        island.set_fullscreen_hidden(False)
        island.showNormal()
        island.expand()
        island.raise_()
        island.request_focus()

    def build_apps_menu(menu):
        import psutil
        menu.clear()
        windows = ctx.windows.list_windows()
        for window in windows:
            action = menu.addAction(window["title"].replace("&", "&&"))
            action.triggered.connect(lambda _, h=window["hwnd"]: ctx.windows.activate(h))
        visible = {w["exe"].lower() for w in windows}
        running = {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
        for exe in cfg.get("apps.restore_hotkey") or {}:
            if exe.lower() in running - visible:
                action = menu.addAction(exe)
                action.triggered.connect(lambda _, e=exe: ctx.windows.restore_running(e))
        if not menu.actions():
            menu.addAction("没有可唤醒的窗口").setEnabled(False)

    def build_tray_menu():
        tmenu.clear()
        tmenu.addAction("唤醒灵动岛").triggered.connect(foreground_island)
        tmenu.addAction("展开 / 收起").triggered.connect(lambda: island.toggle())
        tmenu.addAction("重启程序").triggered.connect(restart_app)
        apps_menu = tmenu.addMenu("唤醒应用窗口")
        apps_menu.aboutToShow.connect(lambda: build_apps_menu(apps_menu))
        build_menu(tmenu)

    tmenu.aboutToShow.connect(build_tray_menu)
    tray.setContextMenu(tmenu)
    tray.activated.connect(lambda r: island.toggle() if r == QtWidgets.QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()

    # ---------------- 收起态：时间天气与小形象每隔几十秒自动轮换 ----------------
    def auto_cycle():
        if island.expanded or island.passthrough() or compact.mount_active() or compact.view not in ("clock", "pet"):
            return
        compact.set_view("pet" if compact.view == "clock" else "clock")
        island._kick()
    cyc = int(cfg.get("island.auto_cycle_s", 30) or 0)
    if cyc > 0:
        QtCore.QTimer(app, interval=cyc * 1000, timeout=auto_cycle).start()

    # ---------------- 全屏时隐藏 ----------------
    def check_fullscreen():
        if not cfg.get("island.hide_fullscreen", True):
            island.set_fullscreen_hidden(False)
            return
        try:
            island.set_fullscreen_hidden(ctx.windows.foreground_is_fullscreen(int(island.winId())))
        except Exception:  # noqa: BLE001
            pass
    fs_timer = QtCore.QTimer(app, interval=1000, timeout=check_fullscreen)

    # ---------------- 启动 ----------------
    island.show()
    if island.expand_mode() != "never":
        # 吸附动画时长不定：反复尝试，直到真正展开并保持，绝不让启动停在收起态。
        island._startup_tries = 0
        def _startup_expand():
            island._startup_tries += 1
            if not island.expanded:
                island.expand()
            if island.expanded:
                island.locks.add("pin")
            elif island._startup_tries < 40:
                QtCore.QTimer.singleShot(100, _startup_expand)
        QtCore.QTimer.singleShot(60, _startup_expand)
    for s in (ctx.system_media, ctx.audio, ctx.brightness, ctx.radio, ctx.windows, ctx.notify,
              ctx.weather, ctx.clash, ctx.translate, ctx.clipboard, ctx.mailcheck, ctx.learn):
        try:
            if hasattr(s, "start"):
                s.start()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    if "stock" in island.nav.keys():
        ctx.stocks.start()
    fs_timer.start()
    harness.start()
    if getattr(cfg, "load_error", ""):
        # T01_LOAD_ERROR_TOAST: 启动时配置损坏/迁移写入失败，给出可操作提示（配置保持默认/上次有效，原文件已另存备份）
        QtCore.QTimer.singleShot(900, lambda msg=str(cfg.load_error): island.activity(
            {"glyph": G.GEAR, "title": "配置读取异常", "sub": _safe_error_text(msg, 48)}, 5.0))
    if cfg.needs_onboarding():
        QtCore.QTimer.singleShot(650, lambda: show_onboarding(False))

    def shutdown():
        # RC01-R2: 退出开始即停止接收新的后台任务；关键数据池等待安全取消/完成，网络池中止可取消任务。
        bg.shutdown()
        # RC01-R2: 退出前安全结束录制线程，完成 WAV/MP4 收尾，避免用户录制文件被中断或残留 ffmpeg 进程。
        for rec_svc in (ctx.recorder, ctx.audio_recorder):
            try:
                if getattr(rec_svc, "running", False):
                    rec_svc.stop(wait=True)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        ctx.live.stop(wait=True)
        for s in (ctx.system_media, ctx.audio, ctx.brightness, ctx.radio, ctx.notify, ctx.stocks,
                  ctx.weather, ctx.clash, ctx.translate, ctx.clipboard, ctx.mailcheck, ctx.learn):
            try:
                s.stop()
            except Exception:  # noqa: BLE001
                pass
        harness.stop()
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.winmm.timeEndPeriod(1)
            except Exception:  # noqa: BLE001
                pass
        cfg.save()
        lock.unlock()
    app.aboutToQuit.connect(shutdown)
    return app.exec()
