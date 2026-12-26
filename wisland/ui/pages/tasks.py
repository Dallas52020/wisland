# -*- coding: utf-8 -*-
"""任务清单页面：左侧分类胶囊 + 右侧 12×12 大卡片预览；点击卡片弹出可钉到桌面的纵向清单窗口。"""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.config import cfg
from ..containers import BIG_GAP_CELLS, BIG_PITCH_CELLS, button_path, button_size
from ..theme import G, W, icon_font, theme, ui_font
from ..widgets import Hoverable, IconButton, Label, LineEdit, ScrollArea, frosted_big_card, hbox, painter, vbox
from .base import Page

Qt = QtCore.Qt


def _grid_step() -> int:
    try:
        return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
    except Exception:  # noqa: BLE001
        return 20


class TaskAddButton(Hoverable):
    """3×3 正圆添加按钮。"""
    def __init__(self, tip: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(button_size(), button_size())
        if tip:
            self.setToolTip(tip)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(QtGui.QPen(theme.outline()))
        p.setBrush(QtGui.QColor(theme.card(1.0 + 0.5 * self._hover.x)))
        p.drawPath(button_path(r))
        p.setFont(icon_font(24))
        p.setPen(theme.text(0.95))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, G.ADD)


class TaskRow(Hoverable):
    """单条任务卡片：左侧圆形勾选框，中间任务文本，右侧删除。"""
    toggled = QtCore.Signal(str, bool)
    deleted = QtCore.Signal(str)

    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        self.item = dict(item)
        self._st = _grid_step()
        self.setFixedHeight(self._st * 3)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setToolTip(self.item.get("text", ""))

    def _check_rect(self) -> QtCore.QRectF:
        return QtCore.QRectF(16, (self.height() - 26) / 2.0, 26, 26)

    def _del_rect(self) -> QtCore.QRectF:
        return QtCore.QRectF(self.width() - 42, (self.height() - 28) / 2.0, 28, 28)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            pos = e.position()
            if self._check_rect().contains(pos):
                self.toggled.emit(self.item.get("id", ""), not bool(self.item.get("done")))
                e.accept()
                return
            if self._del_rect().contains(pos):
                self.deleted.emit(self.item.get("id", ""))
                e.accept()
                return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        done = bool(self.item.get("done"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card(1.6 + 0.4 * self._hover.x))
        p.drawRoundedRect(r, 20, 20)
        cr = self._check_rect()
        if done:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor("#30d158"))
            p.drawEllipse(cr)
            p.setFont(icon_font(12))
            p.setPen(QtGui.QColor("#ffffff"))
            p.drawText(cr, Qt.AlignmentFlag.AlignCenter, G.CHECK)
        else:
            pen = QtGui.QPen(theme.text(0.62), 2.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(cr.adjusted(1.1, 1.1, -1.1, -1.1))
        text = self.item.get("text", "")
        font = ui_font(13.5, W.Normal if done else W.Medium)
        font.setStrikeOut(done)
        p.setFont(font)
        fm = QtGui.QFontMetrics(font)
        tr = QtCore.QRectF(54, 0, max(10, self.width() - 54 - 52), self.height())
        elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(tr.width()))
        p.setPen(theme.text3() if done else theme.text(0.95))
        p.drawText(tr, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        p.setFont(icon_font(14))
        p.setPen(theme.text(0.38 if not done else 0.24))
        p.drawText(self._del_rect(), Qt.AlignmentFlag.AlignCenter, G.CLOSE)


class TaskEmptyCard(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        st = _grid_step()
        self.setFixedHeight(st * 3)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card(1.2))
        p.drawRoundedRect(r, 20, 20)
        p.setFont(ui_font(12.5))
        p.setPen(theme.text3())
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, "还没有任务，在上方输入添加")


class TaskCategoryChip(Hoverable):
    """分类选择胶囊：6×2 格（与天气 / 股票 / 用量左侧胶囊同单位）。"""
    def __init__(self, cid: str, title: str, parent=None):
        super().__init__(parent)
        self.cid, self.title = cid, title
        self.count = 0
        self.selected = False
        st = _grid_step()
        self.setFixedSize(st * 6, st * 2)
        self.setToolTip(f"打开「{title}」清单")

    def set_count(self, n: int):
        if n != self.count:
            self.count = n
            self.update()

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
        tf = ui_font(11, W.Medium, num=True)
        fm_t = QtGui.QFontMetrics(tf)
        tag = str(self.count)
        tw = fm_t.horizontalAdvance(tag)
        nf = ui_font(12.5, W.DemiBold)
        fm = QtGui.QFontMetrics(nf)
        x = r.x() + 10
        right = r.right() - 10
        name_w = max(10, int(right - tw - 4 - x))
        p.setFont(nf)
        p.setPen(theme.pill_text() if self.selected else theme.text(0.9))
        p.drawText(QtCore.QRectF(x, r.y(), name_w, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(self.title, Qt.TextElideMode.ElideRight, name_w))
        p.setFont(tf)
        p.setPen(theme.text3() if not self.selected else theme.pill_text(0.72))
        p.drawText(QtCore.QRectF(right - tw, r.y(), tw + 2, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, tag)


class TaskPreviewCard(Hoverable):
    """清单预览大卡片：12×12 格（240×240 @ step20），每个分类一张；点击弹出纵向清单窗口。"""
    def __init__(self, cid: str, title: str, parent=None):
        super().__init__(parent)
        self.cid, self.title = cid, title
        self.items: list[dict] = []
        self.rows: list["TaskRow"] = []

    def set_items(self, items: list[dict]):
        self.items = [dict(it) for it in (items or [])]
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        frosted_big_card(p, r, boost=0.12 * self._hover.x)
        k = r.height() / 200.0
        nf = ui_font(15 * k, W.DemiBold)
        p.setFont(nf)
        p.setPen(theme.text(0.95))
        nw = r.width() - 48 * k
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, nw, 24 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   QtGui.QFontMetrics(nf).elidedText(self.title, Qt.TextElideMode.ElideRight, int(nw)))
        p.setFont(ui_font(11.5 * k, num=True))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, nw, 24 * k),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{len(self.items)} 项")
        if not self.items:
            p.setFont(ui_font(13 * k))
            p.setPen(theme.text3())
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "还没有任务")
        else:
            y0 = r.y() + 58 * k
            step = 30 * k
            for i, it in enumerate(self.items[:4]):
                cy = y0 + i * step
                cr = QtCore.QRectF(r.x() + 24 * k, cy + (step - 16 * k) / 2.0, 16 * k, 16 * k)
                done = bool(it.get("done"))
                if done:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QtGui.QColor("#30d158"))
                    p.drawEllipse(cr)
                    p.setFont(icon_font(9 * k))
                    p.setPen(QtGui.QColor("#ffffff"))
                    p.drawText(cr, Qt.AlignmentFlag.AlignCenter, G.CHECK)
                else:
                    p.setPen(QtGui.QPen(theme.text(0.55), 1.6 * k))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(cr.adjusted(0.8 * k, 0.8 * k, -0.8 * k, -0.8 * k))
                tf = ui_font(13 * k, W.Normal if done else W.Medium)
                tf.setStrikeOut(done)
                p.setFont(tf)
                tx = r.x() + 48 * k
                tw = r.width() - 48 * k - 24 * k
                p.setPen(theme.text3() if done else theme.text(0.92))
                p.drawText(QtCore.QRectF(tx, cy, tw, step),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           QtGui.QFontMetrics(tf).elidedText(str(it.get("text") or ""),
                                                             Qt.TextElideMode.ElideRight, int(tw)))
            if len(self.items) > 4:
                p.setFont(ui_font(11.5 * k, num=True))
                p.setPen(theme.text3())
                p.drawText(QtCore.QRectF(r.x() + 24 * k, r.bottom() - 34 * k, nw, 18 * k),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"+{len(self.items) - 4}")
        p.setFont(ui_font(11.5 * k))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.bottom() - 34 * k, nw, 18 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "点击卡片打开清单")


class TaskListWindow(QtWidgets.QWidget):
    """纵向清单窗口：显示某个分类的全部任务，可添加 / 勾选 / 删除，并可钉到桌面（置顶）。"""
    closed = QtCore.Signal(str)

    WIDTH, HEIGHT = 360, 520

    def __init__(self, svc, cid: str, title: str):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.svc = svc
        self.cid = cid
        self.title = title
        self.pinned = False
        self._drag = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.resize(self.WIDTH, self.HEIGHT)
        _st = _grid_step()
        self.head_title = Label(title, 15, W.DemiBold)
        self.head_count = Label("0 项", 11.5, level=3)
        self.pin_btn = IconButton(G.UNPIN, 34, 14, "钉到桌面")
        self.pin_btn.clicked.connect(self._toggle_pin)
        self.close_btn = IconButton(G.CLOSE, 34, 14, "关闭")
        self.close_btn.clicked.connect(self.close)
        self.sc = ScrollArea()
        self.rows_box = QtWidgets.QWidget()
        self.rows_box.setStyleSheet("background:transparent")
        self.rows_lay = QtWidgets.QVBoxLayout(self.rows_box)
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows_lay.setSpacing(12)
        self.rows_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.sc.setWidget(self.rows_box)
        self.input = LineEdit(f"添加到{title}，按回车确认")
        self.input.setFixedHeight(_st * 3)
        self.input.set_radius(_st * 1.5)
        self.input.setMinimumWidth(0)
        self.input.returnPressed.connect(self._add)
        self.add_btn = TaskAddButton(f"添加到{title}")
        self.add_btn.clicked.connect(self._add)
        self.rows: list[TaskRow] = []
        header = hbox(self.head_title, 10, self.head_count, None, self.pin_btn, 4, self.close_btn, spacing=0)
        input_row = hbox(self.input, 12, self.add_btn, spacing=0)
        self.setLayout(vbox(header, self.sc, input_row, spacing=14, margins=(20, 16, 16, 18)))
        svc.changed.connect(self._refresh)
        theme.changed.connect(self.update)
        self._refresh()

    def _toggle_pin(self):
        self.pinned = not self.pinned
        self.pin_btn.set_glyph(G.PIN if self.pinned else G.UNPIN)
        self.pin_btn.setToolTip("取消钉住" if self.pinned else "钉到桌面")
        self.pin_btn.set_active(self.pinned)
        was_visible = self.isVisible()
        pos = self.pos()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.pinned)
        if was_visible:
            self.show()
            self.move(pos)

    def _add(self):
        text = self.input.text().strip()
        if not text:
            return
        self.svc.add(text, self.cid)
        self.input.clear()
        self.input.setFocus()

    def _refresh(self):
        while self.rows_lay.count():
            it = self.rows_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.rows = []
        items = self.svc.items(self.cid)
        self.head_count.setText(f"{len(items)} 项")
        if not items:
            self.rows_lay.addWidget(TaskEmptyCard(self.rows_box))
        else:
            for it in items:
                row = TaskRow(it, self.rows_box)
                row.toggled.connect(self.svc.toggle)
                row.deleted.connect(self.svc.remove)
                self.rows_lay.addWidget(row)
                self.rows.append(row)
        self.rows_lay.activate()

    # ---------- 窗口外观与拖动 ----------
    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = theme.tint()
        bg.setAlpha(252)
        p.setPen(QtGui.QPen(theme.outline(), 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(r, 28, 28)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() <= 58:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag = None
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)

    def closeEvent(self, e):
        self.closed.emit(self.cid)
        super().closeEvent(e)


class TaskAddListButton(Hoverable):
    """添加清单按钮：与分类胶囊同单位 6×2 格，仿照天气页左侧「添加城市」胶囊。"""
    GROW = 0.0

    def __init__(self, text: str = "添加清单", parent=None):
        super().__init__(parent)
        self.text = text
        st = _grid_step()
        self.setFixedSize(st * 6, st * 2)
        self.setToolTip(text)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QtGui.QPen(theme.outline()))
        p.setBrush(QtGui.QColor(theme.card(1.0 + 0.6 * self._hover.x)))
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        f = ui_font(12.5, W.Medium)
        p.setFont(f)
        tw = QtGui.QFontMetrics(f).horizontalAdvance(self.text)
        iw = 16
        x = r.center().x() - (iw + 6 + tw) / 2.0
        p.setFont(icon_font(iw))
        p.setPen(theme.text(0.78 + 0.22 * min(1.0, max(0.0, self._hover.x))))
        p.drawText(QtCore.QRectF(x, r.y(), iw, r.height()), Qt.AlignmentFlag.AlignCenter, G.ADD)
        p.setFont(f)
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(x + iw + 6, r.y(), tw + 4, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)


class TaskPage(Page):
    key, glyph, title, height = "todo", G.CHECK, "任务清单", 240
    auto_fit = True

    def __init__(self, ctx=None):
        super().__init__(ctx)
        self.svc = ctx.tasks
        self._st = _grid_step()
        self.lists: list[dict] = self.svc.lists()
        self.chips: dict[str, TaskCategoryChip] = {}
        self.cards: dict[str, TaskPreviewCard] = {}
        self.windows: dict[str, TaskListWindow] = {}
        for item in self.lists:
            self._ensure_list_widgets(item)
        self.add_list_btn = TaskAddListButton("添加清单", self)
        self.add_list_btn.clicked.connect(self._start_add_list)
        self.add_list_edit = LineEdit("清单名称，按回车确认", self)
        self.add_list_edit.hide()
        self.add_list_edit.setFixedHeight(self._st * 2)
        self.add_list_edit.set_radius(self._st)
        self.add_list_edit.setMinimumWidth(0)
        self.add_list_edit.focus_wanted.connect(self.want_focus)
        self.add_list_edit.returnPressed.connect(self._do_add_list)
        self.add_list_edit.installEventFilter(self)
        self._place_layout()
        self.svc.changed.connect(self._refresh)
        self._refresh()

    def _ensure_list_widgets(self, item: dict):
        cid, name = item["id"], item["name"]
        if cid not in self.chips:
            chip = TaskCategoryChip(cid, name, self)
            chip.clicked.connect(lambda cid=cid: self._open_window(cid))
            self.chips[cid] = chip
            card = TaskPreviewCard(cid, name, self)
            card.clicked.connect(lambda cid=cid: self._open_window(cid))
            self.cards[cid] = card
        else:
            if self.chips[cid].title != name:
                self.chips[cid].title = name
                self.chips[cid].update()
            if self.cards[cid].title != name:
                self.cards[cid].title = name
                self.cards[cid].update()

    def _sync_lists(self):
        new_lists = self.svc.lists()
        changed = [x["id"] for x in new_lists] != [x["id"] for x in self.lists]
        self.lists = new_lists
        valid = set()
        for item in new_lists:
            valid.add(item["id"])
            self._ensure_list_widgets(item)
        for cid, chip in self.chips.items():
            if cid not in valid:
                chip.hide()
        for cid, card in self.cards.items():
            if cid not in valid:
                card.hide()
        if changed:
            self._place_layout()

    def _blocks_cols(self, st: int) -> tuple[int, int]:
        w = 0
        if self.island is not None:
            try:
                w = int(self.island.expand_width()) - 24
            except Exception:  # noqa: BLE001
                w = 0
        if w < 200:
            try:
                w = max(200, int(cfg.get("island.expand_width", 660)) - 24)
            except Exception:  # noqa: BLE001
                w = 796
        ox = max(0, st - 12)
        cols_cells = max(1, (w - 2 * ox) // st)
        return max(1, (cols_cells + BIG_GAP_CELLS) // BIG_PITCH_CELLS), ox

    def _place_layout(self):
        """TASK_PREVIEW_GRID: 左侧纵向清单胶囊列 + 添加清单按钮 + 右侧每个清单一张 12×12 预览大卡片。"""
        st = _grid_step()
        self._st = st
        _cols, ox = self._blocks_cols(st)
        lw, lh = st * 6, st * 2
        cw = st * 12
        gap = st
        for i, item in enumerate(self.lists):
            chip = self.chips[item["id"]]
            chip.setFixedSize(lw, lh)
            chip.move(ox, i * (lh + gap))
            chip.show()
            chip.raise_()
        add_y = len(self.lists) * (lh + gap)
        self.add_list_btn.setFixedSize(lw, lh)
        self.add_list_btn.move(ox, add_y)
        self.add_list_btn.raise_()
        self.add_list_edit.setFixedSize(lw, lh)
        self.add_list_edit.set_radius(st)
        self.add_list_edit.move(ox, add_y)
        self.add_list_edit.raise_()
        x0 = ox + lw + gap
        avail = max(cw, self.width() - x0 - ox)
        cols_n = max(1, min(len(self.lists) or 1, (avail + gap) // (cw + gap)))
        rows = 0
        for i, item in enumerate(self.lists):
            r, col = divmod(i, cols_n)
            rows = max(rows, r + 1)
            card = self.cards[item["id"]]
            card.setFixedSize(cw, cw)
            card.move(x0 + col * (cw + gap), r * (cw + gap))
            card.show()
            card.raise_()
        cards_bottom = rows * cw + max(0, rows - 1) * gap if rows else 0
        left_bottom = add_y + lh
        self.set_height(max(cards_bottom, left_bottom))

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._place_layout)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_layout()

    def on_show(self):
        super().on_show()
        self._place_layout()
        self._refresh()

    def _refresh(self):
        self._sync_lists()
        for item in self.lists:
            cid = item["id"]
            items = self.svc.items(cid)
            self.cards[cid].set_items(items)
            self.chips[cid].set_count(len(items))
        for cid, win in list(self.windows.items()):
            if win.isVisible():
                self.chips[cid].selected = True
                self.chips[cid].update()

    def _start_add_list(self):
        self.add_list_btn.hide()
        self.add_list_edit.clear()
        self.add_list_edit.show()
        self._place_layout()
        self.want_focus()
        self.add_list_edit.setFocus()

    def _end_add_list(self):
        self.add_list_edit.hide()
        self.add_list_btn.show()
        self._place_layout()
        if self.island is not None:
            self.island.release_focus()

    def _do_add_list(self):
        name = self.add_list_edit.text().strip()
        if name:
            self.svc.add_list(name)
        self._end_add_list()

    def eventFilter(self, obj, ev):
        if obj is self.add_list_edit and ev.type() == QtCore.QEvent.Type.KeyPress \
                and ev.key() == Qt.Key.Key_Escape:
            self._end_add_list()
            return True
        if obj is self.add_list_edit and ev.type() == QtCore.QEvent.Type.FocusOut \
                and not self.add_list_edit.text().strip():
            self._end_add_list()
        return super().eventFilter(obj, ev)

    def _open_window(self, cid: str):
        name = next((x["name"] for x in self.lists if x["id"] == cid), cid)
        win = self.windows.get(cid)
        if win is not None:
            try:
                if win.isVisible():
                    win.raise_()
                    win.activateWindow()
                    return
            except RuntimeError:
                self.windows.pop(cid, None)
        win = TaskListWindow(self.svc, cid, name)
        win.closed.connect(self._win_closed)
        self.windows[cid] = win
        card = self.cards.get(cid)
        win_w, win_h = win.WIDTH, win.HEIGHT
        x, y = 80, 80
        if card is not None:
            tl = card.mapToGlobal(QtCore.QPoint(0, 0))
            tr = tl + QtCore.QPoint(card.width(), 0)
            screen = QtGui.QGuiApplication.screenAt(tl + QtCore.QPoint(card.width() // 2, card.height() // 2)) \
                or QtGui.QGuiApplication.primaryScreen()
            if screen is not None:
                av = screen.availableGeometry()
                x = tr.x() + 12
                if x + win_w > av.right():
                    x = tl.x() - 12 - win_w
                if x < av.left():
                    x = av.left() + 12
                y = tl.y()
                if y + win_h > av.bottom():
                    y = max(av.top() + 12, av.bottom() - win_h)
                if y < av.top():
                    y = av.top() + 12
        win.move(x, y)
        win.show()
        win.raise_()
        win.activateWindow()
        self.chips[cid].selected = True
        self.chips[cid].update()

    def _win_closed(self, cid: str):
        self.windows.pop(cid, None)
        chip = self.chips.get(cid)
        if chip is not None:
            chip.selected = False
            chip.update()
