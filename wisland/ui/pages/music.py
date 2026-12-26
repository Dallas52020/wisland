# -*- coding: utf-8 -*-
"""音乐页：播放器卡片（封面 / 歌词 / 进度 / 控制）+ 本地播放列表卡片。"""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.config import cfg
from ...services.localplayer import _title_of
from ..theme import G, W, icon_font, theme, ui_font
from ..widgets import Card, frosted_big_card, hbox, painter
from .base import Page
from .home import MediaCard

Qt = QtCore.Qt


class PlaylistCard(Card):
    """本地播放列表卡片：曲目列表、当前播放高亮、点击切歌、滚轮滚动。"""
    play_requested = QtCore.Signal(int)

    PAD = 14.0
    HEAD_H = 34.0
    ROW_H = 28.0

    def __init__(self, parent=None):
        super().__init__(parent, 56, glass=True)
        self.tracks: list[str] = []
        self.current = -1
        self.playing = False
        self.folder = ""
        self._scroll = 0
        self._hover = -1
        self.setMouseTracking(True)

    # ---------- 数据 ----------
    def set_state(self, tracks, current=-1, playing=False, folder=""):
        self.tracks = [str(t) for t in (tracks or [])]
        self.current = int(current)
        self.playing = bool(playing)
        self.folder = str(folder or "")
        self._hover = -1
        self._clamp()
        self.update()

    def _area(self) -> QtCore.QRectF:
        return QtCore.QRectF(self.PAD, self.HEAD_H, self.width() - 2 * self.PAD,
                             max(0.0, self.height() - self.HEAD_H - self.PAD))

    def _rows(self) -> int:
        return max(1, int(self._area().height() // self.ROW_H))

    def _clamp(self):
        self._scroll = max(0, min(self._scroll, max(0, len(self.tracks) - self._rows())))

    def _row_at(self, pos: QtCore.QPointF) -> int:
        a = self._area()
        if not self.tracks or not a.contains(pos):
            return -1
        i = self._scroll + int((pos.y() - a.top()) // self.ROW_H)
        return i if 0 <= i < len(self.tracks) else -1

    # ---------- 交互 ----------
    def mouseMoveEvent(self, e):
        i = self._row_at(e.position())
        if i != self._hover:
            self._hover = i
            self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        if self._hover != -1:
            self._hover = -1
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            i = self._row_at(e.position())
            if i >= 0:
                self.play_requested.emit(i)
        e.accept()

    def wheelEvent(self, e):
        if len(self.tracks) <= self._rows():
            return
        d = e.angleDelta().y() or e.angleDelta().x()
        if d:
            self._scroll += 1 if d < 0 else -1
            self._clamp()
            self.update()
            e.accept()

    # ---------- 绘制 ----------
    def paintEvent(self, e):
        p = painter(self)
        full = QtCore.QRectF(self.rect())
        frosted_big_card(p, full)

        p.setFont(ui_font(12.5, W.DemiBold))
        p.setPen(theme.text(0.95))
        p.drawText(QtCore.QRectF(self.PAD, 8, self.width() - 2 * self.PAD, 22),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "播放列表")
        if self.tracks:
            p.setFont(ui_font(10.5, num=True))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(self.PAD, 8, self.width() - 2 * self.PAD, 22),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{len(self.tracks)} 首")

        a = self._area()
        if not self.tracks:
            cy = a.center().y()
            p.setFont(ui_font(12, W.Medium))
            p.setPen(theme.text2())
            p.drawText(QtCore.QRectF(self.PAD, cy - 22, a.width(), 22),
                       Qt.AlignmentFlag.AlignCenter, "还没有本地歌单")
            p.setFont(ui_font(10.5))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(self.PAD, cy + 2, a.width(), 20),
                       Qt.AlignmentFlag.AlignCenter, "设置 → 音乐 → 选择文件夹")
            return

        p.save()
        p.setClipRect(a)
        rows = self._rows()
        for r in range(rows):
            i = self._scroll + r
            if i >= len(self.tracks):
                break
            y = a.top() + r * self.ROW_H
            rect = QtCore.QRectF(a.left(), y + 1, a.width(), self.ROW_H - 2)
            active = i == self.current
            if active or i == self._hover:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.hover() if not active else theme.card(2.2))
                p.drawRoundedRect(rect, 8, 8)
            x = rect.left() + 8
            if active:
                p.setFont(icon_font(11))
                p.setPen(theme.accent)
                p.drawText(QtCore.QRectF(x, y, 16, self.ROW_H), Qt.AlignmentFlag.AlignCenter,
                           G.PAUSE if self.playing else G.PLAY)
                x += 20
            title, artist = _title_of(self.tracks[i])
            label = title if not artist else f"{title} · {artist}"
            p.setFont(ui_font(11.5, W.DemiBold if active else W.Normal))
            p.setPen(theme.text(1.0 if active else 0.88))
            fm = QtGui.QFontMetrics(p.font())
            w = max(10, int(rect.right() - 8 - x))
            p.drawText(QtCore.QRectF(x, y, w, self.ROW_H),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(label, Qt.TextElideMode.ElideRight, w))
        p.restore()

        n = len(self.tracks)
        if n > rows:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.track())
            bar = QtCore.QRectF(a.right() - 4, a.top(), 3, a.height())
            p.drawRoundedRect(bar, 1.5, 1.5)
            frac = rows / n
            y0 = a.top() + (a.height() * (1.0 - frac)) * (self._scroll / max(1, n - rows))
            p.setBrush(theme.text3())
            p.drawRoundedRect(QtCore.QRectF(bar.left(), y0, 3, a.height() * frac), 1.5, 1.5)


class MusicPage(Page):
    key, glyph, title, height = "music", G.MUSIC, "音乐", 200
    auto_fit = True  # CARD_FIT

    def __init__(self, ctx):
        super().__init__(ctx)
        step = self._step()
        self.media = MediaCard(ctx)
        self.media.setFixedSize(step * 12, step * 12)
        self.playlist = PlaylistCard()
        self.playlist.setFixedSize(step * 12, step * 12)
        self.playlist.play_requested.connect(self._play_track)
        lay = hbox(self.media, step, self.playlist, None, spacing=0)
        lay.setAlignment(self.media, Qt.AlignmentFlag.AlignTop)      # 贴顶：避免卡片被布局纵向居中而偏离网格
        lay.setAlignment(self.playlist, Qt.AlignmentFlag.AlignTop)
        self.setLayout(lay)
        lp = getattr(ctx, "local_player", None)
        if lp is not None:
            lp.changed.connect(self._on_local)
        self._refresh_playlist()

    def _step(self) -> int:
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:  # noqa: BLE001
            return 20

    def _play_track(self, i: int):
        try:
            self.ctx.media.play_index(i)
        except Exception:  # noqa: BLE001
            pass

    def set_media(self, m: dict):
        self.media.set_media(m)

    def set_lyrics(self, lyr):
        self.media.set_lyrics(lyr)

    def set_cover(self, img):
        self.media.set_cover(img)

    def _on_local(self, _st=None):
        self._refresh_playlist()

    def _refresh_playlist(self):
        lp = getattr(self.ctx, "local_player", None)
        tracks = list(getattr(lp, "tracks", []) or []) if lp is not None else []
        cur = int(getattr(lp, "index", -1)) if lp is not None else -1
        playing = bool(getattr(lp, "playing", False)) if lp is not None else False
        folder = ""
        if lp is not None:
            try:
                folder = str(lp.folder() or "")
            except Exception:  # noqa: BLE001
                folder = ""
        self.playlist.set_state(tracks, cur, playing, folder)

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._snap_grid)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._snap_grid()

    def _snap_grid(self):
        step = self._step()
        if self.media.width() != step * 12:
            self.media.setFixedSize(step * 12, step * 12)
        if self.playlist.width() != step * 12:
            self.playlist.setFixedSize(step * 12, step * 12)
        target = getattr(getattr(self, "island", None), "content", None)
        if target is None:
            return
        for _ in range(6):
            QtWidgets.QApplication.processEvents()
            po = self.mapTo(target, QtCore.QPoint(0, 0))
            lay = self.layout()
            m = lay.contentsMargins()
            want_x = max(0, int(step - po.x()))
            want_y = max(0, int(step * 4 - po.y()))
            if m.left() == want_x and m.top() == want_y:
                break
            lay.setContentsMargins(want_x, want_y, m.right(), m.bottom())
            lay.invalidate()
            lay.activate()

    def on_show(self):
        super().on_show()
        isl = getattr(self, "island", None)
        compact = getattr(isl, "compact", None)
        if compact is not None:
            self.media.set_media(getattr(compact, "media", {}) or {})
            self.media.set_lyrics(getattr(compact, "lyrics", None))
            self.media.set_cover(getattr(self.ctx, "media_cover", None))
        self._refresh_playlist()
