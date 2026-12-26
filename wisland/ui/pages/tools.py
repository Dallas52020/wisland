# -*- coding: utf-8 -*-
"""剪贴板历史与日语翻译。"""
from __future__ import annotations

import math
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.config import cfg
from ..anim import clamp
from ..theme import G, W, icon_font, theme, ui_font
from ..widgets import (Segmented, Hoverable, IconButton, Label, LargeCard, LineEdit, PillButton, ScrollArea, TextEdit,
                       Themed, frosted_big_card, glass_surface, hbox, painter, big_card_radius,
                       squircle_path, vbox)


class ModeChip(Hoverable):
    """翻译页左侧模式胶囊：宽 6 格 × 高 2 格，与天气页左侧城市胶囊同宽。"""
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.text = text
        self.selected = False
        try:
            st = max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:  # noqa: BLE001
            st = 20
        self.setFixedSize(st * 6, st * 2)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.active_pill())
            p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        elif self._hover.x > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover.x)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        p.setFont(ui_font(12.5, W.Medium))
        p.setPen(theme.pill_text() if self.selected else theme.text(0.78))
        p.drawText(QtCore.QRectF(r.x() + 16, r.y(), r.width() - 32, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)


class TransBigCard(QtWidgets.QWidget):
    """翻译页大卡片：12×12 格（240×240 @ step20），与音乐 / 天气等大卡片同一材质与圆角。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        theme.changed.connect(self.update)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        frosted_big_card(p, r)
from .base import Page

Qt = QtCore.Qt


class ClipRow(Hoverable):
    """一条剪贴板记录：点击复制；右侧图钉（置顶）和 X（删除）。"""
    pin_toggled = QtCore.Signal()
    delete_clicked = QtCore.Signal()
    PAD = 24        # CLIP_PAD: 大卡片圆角统一后内容保持内收

    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        self.item = item
        self.flash = 0.0
        th = item.get("thumb")
        self.pm = QtGui.QPixmap.fromImage(th) if isinstance(th, QtGui.QImage) and not th.isNull() else None
        # CLIP_ROW_12x12: 卡片 12×12 格（240×240 @ step20）
        _st = self._step()
        self.setFixedSize(_st * 12, _st * 12)

    def _step(self) -> int:
        try:
            _v = int(cfg.get("dev.grid_step", 20))
        except Exception:
            _v = 20
        return max(4, min(64, _v))

    def resizeEvent(self, e):
        self.setMouseTracking(True)
        self._hot = None

    def _pin_rect(self):
        return QtCore.QRectF(self.width() - self.PAD - 54, self.height() - 48, 28, 28)

    def _del_rect(self):
        return QtCore.QRectF(self.width() - self.PAD - 28, self.height() - 48, 28, 28)

    def mouseMoveEvent(self, e):
        hot = "pin" if self._pin_rect().contains(e.position()) else "del" if self._del_rect().contains(e.position()) else None
        if hot != self._hot:
            self._hot = hot
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            if self._pin_rect().contains(e.position()):
                self.pin_toggled.emit()
                return
            if self._del_rect().contains(e.position()):
                self.delete_clicked.emit()
                return
        super().mouseReleaseEvent(e)

    def mark_copied(self):
        self.flash = 1.0
        self.update()
        def off():
            try:
                self.flash = 0.0
                self.update()
            except RuntimeError:      # 行已被重建删除
                pass
        QtCore.QTimer.singleShot(900, off)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        sc = self.press_scale()
        p.translate(r.center())
        p.scale(sc, sc)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen)
        # CLIP_GLASS: 剪贴板卡片用液态玻璃（与主页卡片同材质）
        if self.flash:
            p.setBrush(theme.active_pill())
            p.drawPath(squircle_path(r, big_card_radius(r)))
        else:
            frosted_big_card(p, r, boost=0.16 * self._hover.x)
        body = QtCore.QRectF(r.x() + self.PAD, r.y() + self.PAD, r.width() - self.PAD * 2, r.height() - self.PAD - 56)
        if self.flash:
            p.setFont(ui_font(14, W.DemiBold))
            p.setPen(theme.pill_text())
            p.drawText(body, Qt.AlignmentFlag.AlignCenter, "已复制")
        elif self.pm is not None:
            path = QtGui.QPainterPath()
            path.addRoundedRect(body, 10, 10)
            p.save()
            p.setClipPath(path)
            p.setBrush(theme.track())
            p.drawRoundedRect(body, 10, 10)
            img = self.pm.scaled(body.size().toSize() * 2, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            img.setDevicePixelRatio(2)
            off = QtCore.QPointF((body.width() - img.width() / 2) / 2, (body.height() - img.height() / 2) / 2)
            p.drawPixmap(body.topLeft() + off, img)
            p.restore()
        else:
            txt = " ".join((self.item.get("text") or "").split())
            p.setFont(ui_font(12.5))
            p.setPen(theme.text())
            fm = QtGui.QFontMetrics(p.font())
            lines = max(1, int(body.height() // fm.lineSpacing()))
            # 手动按宽度断行，最多 lines 行，末行省略
            out, cur = [], ""
            for ch in txt:
                if fm.horizontalAdvance(cur + ch) > body.width():
                    out.append(cur)
                    cur = ch
                    if len(out) >= lines:
                        break
                else:
                    cur += ch
            if len(out) < lines and cur:
                out.append(cur)
            if len(out) == lines and (len("".join(out)) < len(txt)):
                out[-1] = fm.elidedText(out[-1] + "…", Qt.TextElideMode.ElideRight, int(body.width()))
            for i, line in enumerate(out[:lines]):
                p.drawText(QtCore.QRectF(body.x(), body.y() + i * fm.lineSpacing(), body.width(), fm.lineSpacing()),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
        # 底栏：时间 · 置顶 · 删除
        p.setFont(ui_font(10.5, num=True))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + self.PAD, r.bottom() - 48, 80, 28), Qt.AlignmentFlag.AlignVCenter,
                   time.strftime("%H:%M", time.localtime(self.item.get("time", 0))))
        pinned = self.item.get("pinned")
        for rect, glyph, hot, base in ((self._pin_rect(), G.PIN if pinned else G.UNPIN, self._hot == "pin", 0.9 if pinned else 0.4),
                                       (self._del_rect(), G.CLOSE, self._hot == "del", 0.4)):
            if hot:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.hover())
                p.drawEllipse(rect)
            p.setFont(icon_font(11))
            p.setPen(theme.text(1.0 if hot else base))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, glyph)


class ClipboardPage(Page):
    key, glyph, title, height = "clip", G.CLIP, "剪贴板", 400

    def __init__(self, ctx):
        super().__init__(ctx)
        _st = self._step()
        self.sc = ScrollArea()
        # CLIP_HSTRIP: 单行 10×10 大卡片横向排列；隐藏滚动条，滚轮仍可左右滚动
        self.sc.setWidgetResizable(False)
        self.sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list = QtWidgets.QHBoxLayout(self.sc.inner)
        self.list.setContentsMargins(max(0, _st - 12), 0, max(0, _st - 12), 0)
        self.list.setSpacing(_st)
        self.sc.horizontalScrollBar().setSingleStep(_st * 6)
        self.sc.viewport().installEventFilter(self)
        self.sc.inner.installEventFilter(self)
        lay = vbox(self.sc, spacing=0)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.setLayout(lay)
        ctx.clipboard.changed.connect(self._changed)
        self._dirty = True
        self._shown_n = len(ctx.clipboard.items())  # PAGE_AUTO_FIT: 实际条目数决定页面高度
        self.height = self.content_height()
        self._just = None

    def _step(self) -> int:
        try:
            _v = int(cfg.get("dev.grid_step", 20))
        except Exception:
            _v = 20
        return max(4, min(64, _v))

    def content_height(self) -> int:
        """PAGE_AUTO_FIT: 有内容时固定为单行 10×10 卡片高度，空列表为最小高度。"""
        return self._page_h()

    def _page_h(self) -> int:
        # CLIP_HSTRIP: 仅一行 12×12 卡片高度
        st = self._step()
        n = max(0, int(getattr(self, "_shown_n", 0)))
        if n <= 0:
            return int(self.fit_min)
        return st * 12

    def _changed(self):
        self._dirty = True
        if self.active:
            self.refresh()

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.Wheel:
            d = ev.angleDelta().y() or ev.pixelDelta().y()
            if not d:
                d = ev.angleDelta().x() or ev.pixelDelta().x()
            if d:
                bar = self.sc.horizontalScrollBar()
                bar.setValue(bar.value() - int(round(d / 120.0 * bar.singleStep())))
            return True
        if ev.type() == QtCore.QEvent.Type.ContextMenu and obj in (self.sc.viewport(), self.sc.inner):
            self._blank_menu()
            return True
        return super().eventFilter(obj, ev)

    def refresh(self):
        self._dirty = False
        while self.list.count():
            it = self.list.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        q = ""
        n = 0
        for item in self.ctx.clipboard.items():
            if q and (item.get("kind") != "text" or q not in (item.get("text") or "").lower()):
                continue
            row = ClipRow(item, self.sc.inner)
            row.installEventFilter(self)
            iid = item["id"]
            row.clicked.connect(lambda iid=iid, row=row: self._copy(iid, row))
            row.pin_toggled.connect(lambda iid=iid, it=item: self.ctx.clipboard.pin(iid, not it.get("pinned")))
            row.delete_clicked.connect(lambda iid=iid: self.ctx.clipboard.remove(iid))
            row.right_clicked.connect(lambda item=item: self._item_menu(item))  # STATION_CLIP_INTEROP
            self.list.addWidget(row)
            if self._just and self._just[0] == iid and time.monotonic() - self._just[1] < 0.9:
                row.mark_copied()
            n += 1
        st = self._step()
        inner = self.sc.inner
        m = self.list.contentsMargins()
        cw = st * 12
        inner.setFixedSize(max(1, m.left() + m.right() + n * cw + max(0, n - 1) * self.list.spacing()),
                           m.top() + m.bottom() + cw)
        self.sc.setFixedHeight(m.top() + m.bottom() + cw)
        self.sc.setVisible(n > 0)
        self._shown_n = n
        self.set_height(self.content_height())        # PAGE_AUTO_FIT: 单行横向列表，高度固定
        QtCore.QTimer.singleShot(0, self._sync_scroll)

    def _sync_scroll(self):
        bar = self.sc.horizontalScrollBar()
        bar.setRange(0, max(0, self.sc.inner.width() - self.sc.viewport().width()))
        bar.setValue(min(bar.value(), bar.maximum()))

    def _copy(self, iid, row):
        """点击 = 复制到剪贴板（不粘贴）。"""
        self._just = (iid, time.monotonic())
        row.mark_copied()
        self.ctx.clipboard.copy(iid)

    def _item_menu(self, item: dict):
        """STATION_CLIP_INTEROP: 剪贴板条目右键菜单：存入中转站 / 删除这个 / 全部清空。"""
        from .system import styled_menu
        m = styled_menu(self)
        a = m.addAction("存入中转站")
        a.triggered.connect(lambda _c=False, item=item: self._to_station(item))
        m.addSeparator()
        d = m.addAction("删除这个")
        d.triggered.connect(lambda _c=False, iid=item.get("id"): self.ctx.clipboard.remove(iid))
        c = m.addAction("全部清空")
        c.triggered.connect(lambda _c=False: self.ctx.clipboard.clear())
        isl = getattr(self.ctx, "island", None)
        if isl is not None:
            isl.locks.add("menu")
            m.aboutToHide.connect(lambda: isl.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def _blank_menu(self):
        """剪贴板空白处右键菜单：全部清空。"""
        from .system import styled_menu
        m = styled_menu(self)
        c = m.addAction("全部清空")
        c.setEnabled(bool(self.ctx.clipboard.items()))
        c.triggered.connect(lambda: self.ctx.clipboard.clear())
        isl = getattr(self.ctx, "island", None)
        if isl is not None:
            isl.locks.add("menu")
            m.aboutToHide.connect(lambda: isl.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def _to_station(self, item: dict):
        svc = getattr(self.ctx, "station", None)
        if svc is None:
            return
        isl = getattr(self.ctx, "island", None)
        try:
            res = svc.add_clipboard_item(item)
        except Exception as e:  # noqa: BLE001
            if isl is not None:
                isl.activity({"glyph": G.CLIP, "title": "存入中转站失败", "sub": str(e)[:60]}, 3.0)
            return
        if isinstance(res, dict) and res.get("errors"):
            if isl is not None:
                isl.activity({"glyph": G.CLIP, "title": "存入中转站失败", "sub": str(res["errors"][0])[:60]}, 3.2)
        elif res is not None:
            if isl is not None:
                isl.activity({"glyph": G.CHECK, "title": "已存入中转站"}, 2.0)

    def on_show(self):
        super().on_show()
        if self._dirty:
            self.refresh()


class LiveView(QtWidgets.QWidget):
    """实时字幕：日语小字（可点词查词）+ 中文大字，最新的在最下面；正在说的一句（草稿）实时更新。"""
    MAX = 80
    word_clicked = QtCore.Signal(object, dict)      # (Token, 所在字幕行)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[dict] = []          # {sid, jp, zh, final}
        self.partial = ""
        self.partial_zh = ""
        self.hint = ""
        self.tokens_fn = None               # text -> list[Token]（学习服务提供）
        self._hits: list[tuple[QtCore.QRectF, object, dict]] = []
        self._hover = None
        self.scroll = 0.0                   # 距离底部（最新一行）的滚动距离，0 = 跟随最新
        self._content_h = 0.0
        self._flow_cache: dict = {}
        self._latest_btn: QtCore.QRectF | None = None
        self.setMouseTracking(True)
        theme.changed.connect(self.update)

    def _find(self, sid):
        for r in reversed(self.rows):
            if r["sid"] == sid:
                return r
        return None

    def _row(self, sid):
        r = self._find(sid)
        if r is not None:
            return r
        r = {"sid": sid, "jp": "", "zh": "", "final": False}
        self.rows.append(r)
        del self.rows[:-self.MAX]
        return r

    def on_segment(self, sid, jp):
        before = self._content_h
        r = self._row(sid)
        r["jp"] = jp
        if not r["zh"] and self.partial_zh:
            r["zh"] = self.partial_zh          # 草稿译文先挂到这一句，等最终译文覆盖
        self.partial, self.partial_zh = "", ""
        self._grow(before)
        self.update()

    def on_live(self, sid, zh):
        r = self._find(sid)
        if r is None:
            self.partial_zh = zh               # 句子还没定稿：译文跟着草稿行显示，不单独成行
        elif not r["final"]:
            r["zh"] = zh
        self.update()

    def on_final(self, sid, zh):
        before = self._content_h
        r = self._row(sid)
        r["zh"], r["final"] = zh, True
        self._grow(before)
        self.update()

    def on_partial(self, jp):
        self.partial = jp
        self.update()

    def clear(self):
        self.rows, self.partial, self.partial_zh = [], "", ""
        self.scroll = 0.0
        self._flow_cache.clear()
        self.update()

    # ---------- 滚动：滚轮上翻看历史；有新内容时停在原处，点「回到最新」或滚到底恢复跟随 ----------
    def _max_scroll(self) -> float:
        return max(0.0, self._content_h - self.height() + 8)

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.pixelDelta().y()
        if not d:
            e.ignore()
            return
        self.scroll = clamp(self.scroll + d / 120.0 * 56.0, 0.0, self._max_scroll())
        self.update()
        e.accept()

    def _grow(self, before: float):
        """内容变高时：如果正在看历史，就把滚动量加上增量，保持画面不动。"""
        if self.scroll > 0:
            self._measure()
            self.scroll = clamp(self.scroll + (self._content_h - before), 0.0, self._max_scroll())

    # ---------- 日语行：按词排版（可点击） ----------
    def _flow(self, text: str, w: float, fm: QtGui.QFontMetrics, clickable: bool):
        """返回 [(x, line_index, width, Token|None, piece)] 与行数（按文本 / 宽度缓存，分词只做一次）。"""
        key = (text, int(w), clickable)
        hit = self._flow_cache.get(key)
        if hit is not None:
            return hit
        res = self._flow_raw(text, w, fm, clickable)
        if len(self._flow_cache) > 400:
            self._flow_cache.clear()
        self._flow_cache[key] = res
        return res

    def _flow_raw(self, text: str, w: float, fm: QtGui.QFontMetrics, clickable: bool):
        toks = self.tokens_fn(text) if (clickable and self.tokens_fn) else []
        pieces = [(t.surface, t) for t in toks] if toks else [(ch, None) for ch in text]
        out, x, line = [], 0.0, 0
        for piece, tok in pieces:
            pw = fm.horizontalAdvance(piece)
            if x > 0 and x + pw > w:
                x, line = 0.0, line + 1
            out.append((x, line, pw, tok, piece))
            x += pw
        return out, line + 1

    def paintEvent(self, e):
        p = painter(self)
        w = self.width() - 8
        self._measure()
        self.scroll = clamp(self.scroll, 0.0, self._max_scroll())
        y = self.height() - 4 + self.scroll
        fj, fz = ui_font(12.5), ui_font(16, W.Medium)
        fmj, fmz = QtGui.QFontMetrics(fj), QtGui.QFontMetrics(fz)
        lh = fmj.height() + 1
        flags = int(Qt.AlignmentFlag.AlignLeft) | int(Qt.TextFlag.TextWordWrap)
        items = list(self.rows)
        if self.partial or self.partial_zh:
            items.append({"jp": self.partial, "zh": self.partial_zh, "final": False, "draft": True})
        self._hits = []
        if not items:
            p.setFont(ui_font(13))
            p.setPen(theme.text3())
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.hint)
            return
        for it in reversed(items):
            zh = it.get("zh", "")
            hz = fmz.boundingRect(QtCore.QRect(0, 0, w, 10000), flags, zh).height() if zh else 0
            draft = bool(it.get("draft"))
            flow, nlines = self._flow(it.get("jp", ""), w, fmj, not draft)
            hj = nlines * lh
            if y - hz - hj - 2 > self.height():          # 整条都在可见区下方（正在看历史）：跳过
                y -= hz + hj + 2 + 12
                continue
            y -= hz
            if zh:
                p.setFont(fz)
                p.setPen(theme.text(1.0 if it.get("final") else 0.8))
                p.drawText(QtCore.QRect(4, int(y), w, hz), flags, zh)
            y -= hj + 2
            p.setFont(fj)
            for x, line, pw, tok, piece in flow:
                r = QtCore.QRectF(4 + x, y + line * lh, pw, lh)
                hot = tok is not None and tok.clickable and self._hover is not None \
                    and self._hover[0] == it.get("sid") and self._hover[1] == (line, round(x))
                if hot:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(theme.hover())
                    p.drawRoundedRect(r.adjusted(-2, 0, 2, 0), 5, 5)
                p.setPen(theme.text3() if draft else (theme.text() if hot else theme.text2()))
                p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, piece)
                if tok is not None and tok.clickable and not draft and r.bottom() > 0:
                    self._hits.append((r, tok, it, (line, round(x))))
            y -= 12
            if y < 0:
                break
        # 正在看历史：右下角「回到最新」
        self._latest_btn = None
        if self.scroll > 1:
            f = ui_font(11.5, W.Medium)
            txt = "↓ 回到最新"
            bw = QtGui.QFontMetrics(f).horizontalAdvance(txt) + 22
            br = QtCore.QRectF(self.width() - bw - 6, self.height() - 30, bw, 24)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.card(1.8))
            p.drawRoundedRect(br, 12, 12)
            p.setFont(f)
            p.setPen(theme.text())
            p.drawText(br, Qt.AlignmentFlag.AlignCenter, txt)
            self._latest_btn = br

    def _measure(self):
        """全部字幕的总高度（用于滚动范围）。"""
        w = self.width() - 8
        fj, fz = ui_font(12.5), ui_font(16, W.Medium)
        fmj, fmz = QtGui.QFontMetrics(fj), QtGui.QFontMetrics(fz)
        lh = fmj.height() + 1
        flags = int(Qt.AlignmentFlag.AlignLeft) | int(Qt.TextFlag.TextWordWrap)
        items = list(self.rows)
        if self.partial or self.partial_zh:
            items.append({"jp": self.partial, "zh": self.partial_zh, "draft": True})
        total = 4.0
        for it in items:
            zh = it.get("zh", "")
            hz = fmz.boundingRect(QtCore.QRect(0, 0, w, 10000), flags, zh).height() if zh else 0
            _, nlines = self._flow(it.get("jp", ""), w, fmj, not it.get("draft"))
            total += hz + nlines * lh + 2 + 12
        self._content_h = total

    def _hit(self, pos):
        for r, tok, row, key in self._hits:
            if r.contains(pos):
                return r, tok, row, key
        return None

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        new = (h[2].get("sid"), h[3]) if h else None
        if new != self._hover:
            self._hover = new
            self.setCursor(Qt.CursorShape.PointingHandCursor if h else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        if self._hover is not None:
            self._hover = None
            self.update()

    def mouseReleaseEvent(self, e):
        if self._latest_btn is not None and self._latest_btn.contains(e.position()):
            self.scroll = 0.0
            self.update()
            return
        h = self._hit(e.position())
        if h and e.button() == Qt.MouseButton.LeftButton:
            self.word_clicked.emit(h[1], h[2])


class LevelBar(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.v = 0.0
        self.setFixedSize(46, 8)

    def set_level(self, v):
        self.v = self.v * 0.6 + float(v) * 0.4
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.track())
        p.drawRoundedRect(r, 4, 4)
        p.setBrush(theme.on_color())
        p.drawRoundedRect(QtCore.QRectF(0, 0, max(8, r.width() * min(1.0, self.v * 1.6)), r.height()), 4, 4)


class WordRow(Hoverable):
    """单词本的一行：单词【读音】 释义；右侧同步状态与删除。"""
    delete_clicked = QtCore.Signal()

    def __init__(self, card, parent=None):
        super().__init__(parent)
        self.card = card
        self.setFixedHeight(50)
        self.setMouseTracking(True)
        self._hot = False

    def _del_rect(self):
        return QtCore.QRectF(self.width() - 32, (self.height() - 26) / 2, 26, 26)

    def mouseMoveEvent(self, e):
        hot = self._del_rect().contains(e.position())
        if hot != self._hot:
            self._hot = hot
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._del_rect().contains(e.position()):
            self.delete_clicked.emit()
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card(0.7 + 0.8 * self._hover.x))
        p.drawRoundedRect(r, 14, 14)
        c = self.card
        x = r.x() + 14
        p.setFont(ui_font(15, W.DemiBold))
        p.setPen(theme.text())
        fm = QtGui.QFontMetrics(p.font())
        p.drawText(QtCore.QRectF(x, r.y(), 200, r.height()), Qt.AlignmentFlag.AlignVCenter, c.word)
        x += fm.horizontalAdvance(c.word) + 6
        if c.reading and c.reading != c.word:
            p.setFont(ui_font(12))
            p.setPen(theme.on_color())
            rd = f"【{c.reading}】"
            p.drawText(QtCore.QRectF(x, r.y(), 200, r.height()), Qt.AlignmentFlag.AlignVCenter, rd)
            x += QtGui.QFontMetrics(p.font()).horizontalAdvance(rd) + 8
        status = {2: "Anki ✓", 1: "已导出"}.get(c.exported, "待同步")
        p.setFont(ui_font(11))
        sw = QtGui.QFontMetrics(p.font()).horizontalAdvance(status) + 4
        tw = r.right() - 44 - sw - x
        meaning = (c.meaning or "").splitlines()[0] if c.meaning else ""
        p.setFont(ui_font(12.5))
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(x, r.y(), max(0, tw), r.height()), Qt.AlignmentFlag.AlignVCenter,
                   QtGui.QFontMetrics(p.font()).elidedText(meaning, Qt.TextElideMode.ElideRight, int(max(0, tw))))
        p.setFont(ui_font(11))
        p.setPen(theme.on_color() if c.exported >= 2 else theme.text3())
        p.drawText(QtCore.QRectF(r.right() - 40 - sw, r.y(), sw, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, status)
        if self._hover.x > 0.05:
            dr = self._del_rect()
            if self._hot:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.hover())
                p.drawEllipse(dr)
            p.setFont(icon_font(11))
            p.setPen(theme.text(0.9 if self._hot else 0.45))
            p.drawText(dr, Qt.AlignmentFlag.AlignCenter, G.CLOSE)


class WordbookView(QtWidgets.QWidget):
    """单词本：搜索 / 查新词、同步到 Anki、导出 .apkg、自动同步开关。"""
    WORDBOOK_MAX_ROWS = 5     # WORDBOOK_FIT: 列表最多直接展示 5 行，超出在列表内滚动
    height_changed = QtCore.Signal()

    def __init__(self, ctx, lookup_cb, parent=None):
        # WORDBOOK_SEARCH_2CELL # WORDBOOK_MARGIN_OFF: 单词本搜索框 2 格高，左右各留 1 格

        super().__init__(parent)
        self.ctx = ctx
        self.lookup_cb = lookup_cb
        self.search = LineEdit("搜索单词本 · 回车查词")
        self.search.setFixedHeight(self._step() * 2)  # WORDBOOK_SEARCH_2CELL
        self.search.textChanged.connect(lambda _: self.refresh())
        self.search.returnPressed.connect(lambda: self.lookup_cb(self.search.text().strip(), {}))
        # WORDBOOK_BTN_GLASS: 三个按钮液态玻璃 2 格高，宽度随内容，文字走主题浅色
        self.sync_btn = PillButton("同步到 Anki", G.REFRESH, height=self._step() * 2, primary=True, glass=True)
        self.sync_btn.clicked.connect(self._sync)
        self.export_btn = PillButton("导出 .apkg", G.OPEN, height=self._step() * 2, glass=True)
        self.export_btn.clicked.connect(self._export)
        self.auto_btn = PillButton("", G.CHECK, height=self._step() * 2, glass=True)
        self.auto_btn.clicked.connect(self._toggle_auto)
        self.count = Label("", 11.5, level=3)
        self.sc = ScrollArea()
        self.list = QtWidgets.QVBoxLayout(self.sc.inner)
        self.list.setContentsMargins(0, 0, 4, 0)
        self.list.setSpacing(6)
        _st = self._step()
        # WORDBOOK_GRID_ALIGN: spacing=0 + 显式 1 格间隔，保证搜索栏/按钮行/列表都压网格线
        self.setLayout(vbox(hbox((self.search, 1), spacing=6),
                            _st,  # WORDBOOK_BTN_GLASS: 与搜索栏保留 1 格
                            hbox(self.sync_btn, self.export_btn, self.auto_btn, None, self.count, spacing=_st),
                            _st,
                            (self.sc, 1), spacing=0))  # WORDBOOK_SEARCH_2CELL # WORDBOOK_BTN_GLASS
        ctx.learn.changed.connect(self._changed)
        self._dirty = True
        self._n = 0
        self._auto_label()

    def _step(self) -> int:  # WORDBOOK_SEARCH_2CELL
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:
            return 20

    def want_focus(self, cb):
        self.search.focus_wanted.connect(cb)

    def _auto_label(self):
        on = bool(cfg.get("learn.auto_sync", False))
        self.auto_btn.set_text("自动同步：开" if on else "自动同步：关")
        self.auto_btn.glyph = G.CHECK if on else G.CLOSE

    def _toggle_auto(self):
        cfg.set("learn.auto_sync", not bool(cfg.get("learn.auto_sync", False)))
        self._auto_label()
        self.ctx.learn.auto_sync()

    def _changed(self):
        self._dirty = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, e):
        if self._dirty:
            self.refresh()

    def refresh(self):
        self._dirty = False
        while self.list.count():
            it = self.list.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        cards = self.ctx.learn.cards(self.search.text().strip())
        for c in cards[:200]:
            row = WordRow(c)
            row.clicked.connect(lambda c=c: self.lookup_cb(c.word, {"sentence": c.sentence, "sentence_zh": c.sentence_zh}))
            row.delete_clicked.connect(lambda cid=c.id: self.ctx.learn.delete([cid]))
            self.list.addWidget(row)
        if not cards:
            self.list.addWidget(Label("空", 12.5, level=3,
                                      align=Qt.AlignmentFlag.AlignCenter))
        self.list.addStretch(1)
        n_new = sum(1 for c in self.ctx.learn.cards() if c.exported < 2)
        self.count.setText(f"{len(cards)} 个词 · 待同步 {n_new}")
        if len(cards) != self._n:
            self._n = len(cards)
            self.height_changed.emit()

    def natural_height(self) -> int:
        """WORDBOOK_FIT: 按当前词条数算内容高度（最多展示 WORDBOOK_MAX_ROWS 行）。"""
        st = self._step()
        rows = min(self._n, self.WORDBOOK_MAX_ROWS)
        rows = max(1, rows)
        list_h = rows * 50 + max(0, rows - 1) * 6
        fixed = st * 2 + st + st * 2 + st
        return fixed + list_h

    def _sync(self):
        ids = self.ctx.learn.unsynced_ids()
        if not ids:
            self.count.setText("没有待同步的词")
            return
        self.count.setText(f"同步中（{len(ids)}）…")
        self.ctx.learn.push_cards(ids)

    def _export(self):
        import time as _t
        from pathlib import Path
        default = Path.home() / "Desktop" / f"灵动小鲸单词本_{_t.strftime('%Y%m%d_%H%M')}.apkg"
        isl = self.ctx.island
        if isl:
            isl.locks.add("dialog")
        try:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(None, "导出 Anki 卡组", str(default), "Anki 卡组 (*.apkg)")
        finally:
            if isl:
                isl.locks.discard("dialog")
        if not path:
            return
        try:
            n = self.ctx.learn.export_apkg(path)
            self.count.setText(f"已导出 {n} 张")
        except Exception as e:  # noqa: BLE001
            self.count.setText(f"导出失败：{e}")


class TranslatePage(Page):
    key, glyph, title, height = "trans", G.TRANSLATE, "翻译", 450  # TRANS_INPUT_7CELL

    def _step(self) -> int:
        try:
            _v = int(cfg.get("dev.grid_step", 20))
        except Exception:
            _v = 20
        return max(4, min(64, _v))

    def __init__(self, ctx):
        super().__init__(ctx)
        self.req = -1
        _st = self._step()
        # TRANS_BIG_CARD: 输入框与译文框均为 12×12 大卡片
        self.input = TextEdit("日语", px=12.5, pad=(0, 0))
        self.input.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.input.focus_wanted.connect(self.want_focus)
        self.input.submit.connect(self.go)
        self.input_card = TransBigCard()
        self.input_card.setFixedSize(_st * 12, _st * 12)
        self.input_card.setLayout(vbox(self.input, margins=(18, 16, 18, 16)))
        go = PillButton("", G.TRANSLATE, height=_st * 2, primary=True, glass=True)
        go.setFixedSize(_st * 4, _st * 2)
        go.setToolTip("翻译")
        go.clicked.connect(self.go)
        clipb = PillButton("", G.CLIP, height=_st * 2, glass=True)
        clipb.setFixedSize(_st * 4, _st * 2)
        clipb.setToolTip("翻译剪贴板")
        clipb.clicked.connect(lambda: ctx.actions.translate_clipboard(show_page=True))
        self.go_btn = go
        self.clip_btn = clipb
        self.copy = IconButton(G.COPY, 30, 13, "复制译文")
        self.copy.clicked.connect(self._copy)
        self.out_card = TransBigCard()
        self.out_card.setFixedSize(_st * 12, _st * 12)
        self.out = QtWidgets.QLabel()
        self.out.setWordWrap(True)
        self.out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.out.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.out.setFont(ui_font(15, W.Medium))
        sc = ScrollArea()
        lay = QtWidgets.QVBoxLayout(sc.inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.out)
        lay.addStretch(1)
        self.state = Label("", 11, level=3)
        self.out_card.setLayout(vbox(hbox(self.state, None, self.copy),
                                     (sc, 1), spacing=4, margins=(18, 12, 12, 14)))
        cards_row = QtWidgets.QHBoxLayout()
        cards_row.setContentsMargins(0, 0, 0, 0)
        cards_row.setSpacing(0)
        cards_row.addWidget(self.input_card)
        cards_row.addSpacing(_st)
        cards_row.addWidget(self.out_card)
        cards_row.addStretch(1)
        text_w = QtWidgets.QWidget()
        text_w.setLayout(vbox(cards_row, None, spacing=_st, margins=(0, 0, 0, 0)))
        self.text_w = text_w

        # 实时字幕（移植自译声：系统声音 → 日语识别 → 翻译）
        # TRANS_LIVE_BTN: 实时字幕「开始聆听」按钮 2×5 格液态玻璃
        self.live_btn = PillButton("开始聆听", G.LIVE, height=_st * 2, primary=True, glass=True)
        self.live_btn.setFixedSize(_st * 5, _st * 2)
        self.live_btn.clicked.connect(lambda: ctx.live.toggle())
        self.live_status = Label("", 11.5, level=3)
        self.level = LevelBar()
        clear = IconButton(G.TRASH, 30, 12, "清空")
        self.view = LiveView()
        self.view.hint = "播放日语视频后点「开始聆听」" + (
            "" if ctx.live.available()[0] else "\n（第一次使用会先自动下载约 630MB 的识别模型）")
        clear.clicked.connect(self.view.clear)
        live_card = LargeCard()  # TRANS_CARD_INDEP: 实时字幕大卡片独立绘制
        live_card.setFixedHeight(_st * 7)  # TRANS_CARD_7CELLS: 大卡片高 7 格（默认 140px）
        live_card.setLayout(vbox((self.view, 1), margins=(10, 8, 10, 8)))
        live_w = QtWidgets.QWidget()
        # LIVE_GAP_1CELL: 按钮行与字幕卡片之间保留 1 格（vbox spacing=8 会叠加，故插 _st - 8）
        live_w.setLayout(vbox(hbox(self.live_btn, self.level, self.live_status, None, clear, spacing=8)
                               , self._step() - 8, live_card, None, spacing=8))
        self.live_w = live_w

        # 查词与单词本（Anki）
        from ..lookup import LookupPopup
        self.popup = LookupPopup(ctx.learn)
        self.live_card = live_card
        self.view.tokens_fn = ctx.learn.tokens
        self.view.word_clicked.connect(self._word_clicked)
        self.book = WordbookView(ctx, self.lookup)
        self.book.want_focus(self.want_focus)

        # TRANS_MODE_CHIPS: 左侧模式胶囊列表，仿照天气页左侧城市选择列（6×2 格、间距 1 格）
        self._mode_index = 0
        self.mode_chips: list[ModeChip] = []
        for i, label in enumerate(("文本", "实时字幕", "单词本")):
            chip = ModeChip(label, self)
            chip.selected = (i == 0)
            chip.clicked.connect(lambda i=i: self._select_mode(i))
            self.mode_chips.append(chip)
        self.modes = QtWidgets.QStackedWidget(self)
        self.modes.addWidget(text_w)
        self.modes.addWidget(live_w)
        self.modes.addWidget(self.book)
        self.book.height_changed.connect(self._sync_height)
        for w in (go, clipb):
            w.setParent(self)
        self._place_layout()  # TRANS_PAGE_FIT: 页面高度跟随当前模式内容

        lv = ctx.live
        lv.segment.connect(self.view.on_segment)
        lv.live_zh.connect(self.view.on_live)
        lv.final_zh.connect(self.view.on_final)
        lv.partial.connect(self.view.on_partial)
        lv.level.connect(self.level.set_level)
        lv.status.connect(self.live_status.setText)
        lv.error.connect(lambda m: self.live_status.setText(m))
        lv.running_changed.connect(self._live_state)
        lv.downloading_changed.connect(self._dl_state)
        theme.changed.connect(self._style)
        self._style()
        ctx.translate.delta.connect(self._delta)
        ctx.translate.finished.connect(self._done)
        ctx.translate.failed.connect(self._fail)
        self._buf = ""
        # 输入框右上角的清空按钮（有内容时才出现）
        self.clear_btn = IconButton(G.CLOSE, 16, 8, "清空", self.input)
        self.clear_btn.clicked.connect(self._clear_all)
        self.clear_btn.hide()
        self.input.textChanged.connect(self._sync_clear)
        self.input.installEventFilter(self)

    def _select_mode(self, i: int):
        i = int(clamp(i, 0, len(self.mode_chips) - 1))
        self._mode_index = i
        for k, chip in enumerate(self.mode_chips):
            chip.selected = (k == i)
            chip.update()
        self._on_mode(i)

    def _on_mode(self, i: int):
        i = int(clamp(i, 0, len(self.mode_chips) - 1))
        self._mode_index = i
        for k, chip in enumerate(self.mode_chips):
            chip.selected = (k == i)
            chip.update()
        self.modes.setCurrentIndex(i)
        if i == 2 and self.book._dirty:
            self.book.refresh()
        self._sync_height()

    def _place_layout(self):
        """TRANS_MODE_CHIPS: 左侧 6×2 格模式胶囊列 + 右上角操作按钮 + 右侧模式内容区，全部对齐网格。"""
        st = self._step()
        ox = max(0, st - 12)
        gap = st
        cw, ch = st * 6, st * 2
        for i, chip in enumerate(self.mode_chips):
            chip.setFixedSize(cw, ch)
            chip.move(ox, i * (ch + gap))
            chip.show()
            chip.raise_()
        bw, bh = st * 4, st * 2
        self.go_btn.setFixedSize(bw, bh)
        self.clip_btn.setFixedSize(bw, bh)
        clip_x = max(ox + cw + gap, self.width() - ox - bw)
        go_x = clip_x - gap - bw
        self.go_btn.move(go_x, 0)
        self.clip_btn.move(clip_x, 0)
        self.go_btn.show()
        self.clip_btn.show()
        self.go_btn.raise_()
        self.clip_btn.raise_()
        x = ox + cw + gap
        sw = max(st * 12, go_x - gap - x)
        self.modes.setGeometry(x, 0, sw, max(1, self.modes.height()))
        self._sync_height()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_layout()

    def _sync_height(self):
        """TRANS_PAGE_FIT: 页面高度随当前模式内容变化（文本 / 实时字幕 / 单词本各自按内容定高）。"""
        st = self._step()
        i = self.modes.currentIndex()
        if i == 0:
            ch = self.text_w.layout().minimumSize().height()
        elif i == 1:
            ch = self.live_w.layout().minimumSize().height()
        else:
            ch = self.book.natural_height()
        self.modes.setFixedHeight(ch)
        total = max(st * 8, st * math.ceil(ch / st - 1e-6))
        self.set_height(total)

    def on_show(self):
        super().on_show()
        if self._mode_index == 2 and self.book._dirty:
            self.book.refresh()
        self._place_layout()

    def lookup(self, word: str, ctx: dict):
        if not word:
            return
        self.popup.island = self.island
        self.popup.show_for(word, sentence=ctx.get("sentence", ""), sentence_zh=ctx.get("sentence_zh", ""))

    def _word_clicked(self, tok, row):
        self.popup.island = self.island
        self.popup.show_for(tok.lemma or tok.surface, surface=tok.surface, reading=tok.reading, pos=tok.pos,
                            sentence=row.get("jp", ""), sentence_zh=row.get("zh", ""),
                            audio=self.ctx.live.clip(row.get("sid", "")))

    def _sync_clear(self):
        self.clear_btn.setVisible(bool(self.input.toPlainText().strip()))
        self._place_clear()

    def _place_clear(self):
        self.clear_btn.move(self.input.width() - self.clear_btn.width() - 2, 0)
        self.clear_btn.raise_()

    def eventFilter(self, obj, ev):
        if obj is self.input and ev.type() == QtCore.QEvent.Type.Resize:
            self._place_clear()
        return False

    def _clear_all(self):
        self.ctx.translate.cancel() if hasattr(self.ctx.translate, "cancel") else None
        self.req = -1
        self.input.clear()
        self.out.setText("")
        self.state.setText("")

    def show_live(self):
        self._select_mode(1)

    def _dl_state(self, on: bool):
        self.live_btn.set_text("取消下载" if on else "开始聆听")
        self.live_btn.primary = not on
        self.live_btn.update()

    def _live_state(self, on: bool):
        self.live_btn.set_text("停止聆听" if on else "开始聆听")
        self.live_btn.primary = not on
        self.live_btn.update()
        if on:
            self.live_status.setText("正在聆听系统声音…")
        else:
            self.level.set_level(0)
            self.live_status.setText("")

    def _style(self):
        self.out.setStyleSheet(f"color:{theme.qss_color(theme.text())};background:transparent")

    def go(self):
        txt = self.input.toPlainText().strip()
        if txt:
            self.ctx.actions.translate_text(txt, show_page=True)

    def start(self, text: str, req: int):
        if self.input.toPlainText().strip() != text.strip():
            self.input.setPlainText(text)
        self.req = req
        self._buf = ""
        self.out.setText("")
        self.state.setText("翻译中…")

    def _delta(self, rid, piece):
        if rid == self.req:
            self._buf += piece
            self.out.setText(self._buf)

    def _done(self, rid, text):
        if rid == self.req:
            self.out.setText(text)
            self.state.setText("")

    def _fail(self, rid, err):
        if rid == self.req:
            self.state.setText("")
            self.out.setText(f"翻译失败：{err}")

    def _copy(self):
        QtGui.QGuiApplication.clipboard().setText(self.out.text())
        self.state.setText("已复制")
