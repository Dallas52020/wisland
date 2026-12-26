# -*- coding: utf-8 -*-
"""灵动小鲸截图工具。

参考开源项目 yufangbo/pyside6-screenshot-tool（MIT License）的多屏合成、遮罩选区、
尺寸提示与标注工具栏思路，按本项目的 PySide6 模块结构独立实现。
"""
from __future__ import annotations

import math
import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from .theme import APP_FONT, ui_font

Qt = QtCore.Qt

TOOLS = [
    ("select", "选择"),
    ("rect", "矩形"),
    ("ellipse", "椭圆"),
    ("arrow", "箭头"),
    ("pen", "画笔"),
    ("text", "文字"),
    ("mosaic", "马赛克"),
]
ACCENT = "#3d9bff"
ANNOTATION_COLOR = "#ff453a"
HANDLE_RADIUS = 4.5
HIT_RADIUS = 8.0


def capture_desktop() -> tuple[QtGui.QPixmap, QtCore.QRect] | None:
    """抓取所有屏幕并合成为一张虚拟桌面图（逻辑像素坐标系）。"""
    app = QtWidgets.QApplication.instance()
    if app is None:
        return None
    screens = QtGui.QGuiApplication.screens()
    if not screens:
        return None
    geom = QtCore.QRect()
    for screen in screens:
        geom = geom.united(screen.geometry())
    if geom.isEmpty():
        return None
    pix = QtGui.QPixmap(geom.size())
    pix.fill(QtGui.QColor("#000000"))
    painter = QtGui.QPainter(pix)
    for screen in screens:
        shot = screen.grabWindow(0)
        if shot.isNull():
            continue
        sg = screen.geometry()
        target = QtCore.QRect(sg.topLeft() - geom.topLeft(), sg.size())
        painter.drawPixmap(target, shot)
    painter.end()
    return pix, geom


class ScreenshotOverlay(QtWidgets.QWidget):
    """全屏截图遮罩与编辑器。完成后发出 done(action, detail)。"""

    done = QtCore.Signal(str, str)

    def __init__(self, desktop: QtGui.QPixmap, geometry: QtCore.QRect, parent=None):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setWindowTitle("灵动小鲸 截图")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(geometry)
        self._desktop = desktop
        self._base_image = desktop.toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)
        self._sel = QtCore.QRectF()
        self._annotations: list[dict] = []
        self._current: dict | None = None
        self._phase = ""
        self._tool = "select"
        self._press = QtCore.QPointF()
        self._sel0 = QtCore.QRectF()
        self._finished = False
        self._toolbar = self._build_toolbar()
        self._edit = self._build_editor()
        self._toolbar.hide()
        self._edit.hide()
        self.setCursor(Qt.CursorShape.CrossCursor)

    # ---------------- UI 构建 ----------------
    def _build_toolbar(self) -> QtWidgets.QWidget:
        bar = QtWidgets.QWidget(self)
        bar.setObjectName("shotToolbar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QtWidgets.QHBoxLayout(bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(4)
        group = QtWidgets.QButtonGroup(bar)
        group.setExclusive(True)
        self._tool_btns: dict[str, QtWidgets.QToolButton] = {}
        for key, label in TOOLS:
            btn = QtWidgets.QToolButton(bar)
            btn.setText(label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, k=key: self._set_tool(k))
            group.addButton(btn)
            lay.addWidget(btn)
            self._tool_btns[key] = btn
        self._tool_btns["select"].setChecked(True)
        for label, slot in (("撤销", self._undo), ("保存", self._save_dialog),
                            ("复制", self._copy), ("取消", self._cancel)):
            btn = QtWidgets.QToolButton(bar)
            btn.setText(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(slot)
            lay.addWidget(btn)
        bar.setStyleSheet(
            "QWidget#shotToolbar{background:rgba(24,26,30,238);border:1px solid rgba(255,255,255,42);border-radius:18px;}"
            "QToolButton{color:#f2f4f7;background:transparent;border:none;border-radius:9px;"
            f"padding:5px 9px;font-family:'{APP_FONT}','Microsoft YaHei UI';font-size:12px;}}"
            "QToolButton:hover{background:rgba(255,255,255,32);}"
            "QToolButton:checked{background:#3d9bff;color:#ffffff;}")
        bar.adjustSize()
        return bar

    def _build_editor(self) -> QtWidgets.QLineEdit:
        edit = QtWidgets.QLineEdit(self)
        edit.setStyleSheet(
            "QLineEdit{background:rgba(0,0,0,120);color:#ff6b62;border:1px dashed #ff6b62;"
            f"border-radius:4px;padding:2px 5px;font-family:'{APP_FONT}','Microsoft YaHei UI';font-size:14px;}}") 
        edit.setMinimumWidth(130)
        edit.hide()
        edit.installEventFilter(self)
        edit.editingFinished.connect(self._commit_text)
        return edit

    # ---------------- 工具状态 ----------------
    def _set_tool(self, key: str):
        self._commit_text()
        self._tool = key if key in {k for k, _ in TOOLS} else "select"
        for k, btn in self._tool_btns.items():
            btn.setChecked(k == self._tool)
        if self._tool in ("rect", "ellipse", "arrow", "pen", "mosaic"):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self._tool == "text":
            self.setCursor(Qt.CursorShape.IBeamCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocus()
        self.update()

    def _has_selection(self) -> bool:
        return self._sel.width() >= 2.0 and self._sel.height() >= 2.0

    def _clamp_point(self, p: QtCore.QPointF) -> QtCore.QPointF:
        return QtCore.QPointF(max(0.0, min(float(self.width()), p.x())),
                              max(0.0, min(float(self.height()), p.y())))

    def _begin_selection(self, pos: QtCore.QPointF):
        self._commit_text()
        if self._tool != "select":
            self._set_tool("select")
        self._annotations.clear()
        self._current = None
        self._toolbar.hide()
        p = self._clamp_point(pos)
        self._press = p
        self._sel = QtCore.QRectF(p, p)
        self._phase = "select"
        self.update()

    def _handle_points(self) -> dict[str, QtCore.QPointF]:
        l, t, r, b = self._sel.left(), self._sel.top(), self._sel.right(), self._sel.bottom()
        cx, cy = (l + r) / 2.0, (t + b) / 2.0
        return {
            "nw": QtCore.QPointF(l, t), "n": QtCore.QPointF(cx, t), "ne": QtCore.QPointF(r, t),
            "e": QtCore.QPointF(r, cy), "se": QtCore.QPointF(r, b), "s": QtCore.QPointF(cx, b),
            "sw": QtCore.QPointF(l, b), "w": QtCore.QPointF(l, cy),
        }

    def _hit_handle(self, pos: QtCore.QPointF) -> str | None:
        if not self._has_selection():
            return None
        for name, pt in self._handle_points().items():
            if math.hypot(pos.x() - pt.x(), pos.y() - pt.y()) <= HIT_RADIUS:
                return name
        return None

    # ---------------- 鼠标交互 ----------------
    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pos = ev.position()
        if self._edit.isVisible():
            self._commit_text()
        if not self._has_selection():
            self._begin_selection(pos)
            return
        if self._sel.contains(pos) and self._tool != "select":
            if self._tool == "text":
                self._start_text(pos)
                return
            self._current = {
                "kind": self._tool,
                "start": pos - self._sel.topLeft(),
                "end": pos - self._sel.topLeft(),
                "points": [pos - self._sel.topLeft()] if self._tool in ("pen", "mosaic") else [],
                "color": ANNOTATION_COLOR,
                "width": 3,
                "brush": 20,
            }
            self._phase = "annotate"
            self.update()
            return
        hit = self._hit_handle(pos)
        if hit:
            self._phase = hit
            self._press = pos
            self._sel0 = QtCore.QRectF(self._sel)
            self._toolbar.hide()
            self.update()
            return
        if self._tool == "select" and self._sel.contains(pos):
            self._phase = "move"
            self._press = pos
            self._sel0 = QtCore.QRectF(self._sel)
            self._toolbar.hide()
            self.update()
            return
        self._begin_selection(pos)

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._phase == "select":
            p = self._clamp_point(pos)
            self._sel = QtCore.QRectF(self._press, p).normalized()
            self.update()
            return
        if self._phase == "move":
            d = pos - self._press
            x = max(0.0, min(float(self.width()) - self._sel0.width(), self._sel0.x() + d.x()))
            y = max(0.0, min(float(self.height()) - self._sel0.height(), self._sel0.y() + d.y()))
            self._sel = self._sel0.translated(x - self._sel0.x(), y - self._sel0.y())
            self.update()
            return
        if self._phase in ("nw", "n", "ne", "e", "se", "s", "sw", "w"):
            p = self._clamp_point(pos)
            d = p - self._press
            l, t, r, b = self._sel0.left(), self._sel0.top(), self._sel0.right(), self._sel0.bottom()
            if "w" in self._phase:
                l = min(r - 8.0, max(0.0, l + d.x()))
            if "e" in self._phase:
                r = max(l + 8.0, min(float(self.width()), r + d.x()))
            if "n" in self._phase:
                t = min(b - 8.0, max(0.0, t + d.y()))
            if "s" in self._phase:
                b = max(t + 8.0, min(float(self.height()), b + d.y()))
            self._sel = QtCore.QRectF(QtCore.QPointF(l, t), QtCore.QPointF(r, b))
            self.update()
            return
        if self._phase == "annotate" and self._current is not None:
            p = pos - self._sel.topLeft()
            if self._current["kind"] in ("pen", "mosaic"):
                pts = self._current["points"]
                if not pts or math.hypot(p.x() - pts[-1].x(), p.y() - pts[-1].y()) >= 1.2:
                    pts.append(p)
            else:
                self._current["end"] = p
            self.update()
            return
        # 光标反馈
        if self._tool != "select":
            return
        hit = self._hit_handle(pos)
        cursors = {
            "nw": Qt.CursorShape.SizeFDiagCursor, "se": Qt.CursorShape.SizeFDiagCursor,
            "ne": Qt.CursorShape.SizeBDiagCursor, "sw": Qt.CursorShape.SizeBDiagCursor,
            "n": Qt.CursorShape.SizeVerCursor, "s": Qt.CursorShape.SizeVerCursor,
            "e": Qt.CursorShape.SizeHorCursor, "w": Qt.CursorShape.SizeHorCursor,
        }
        if hit:
            self.setCursor(cursors[hit])
        elif self._sel.contains(pos):
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor if not self._has_selection() else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if self._phase == "select":
            self._sel = self._sel.normalized().intersected(QtCore.QRectF(self.rect()))
            self._phase = ""
            if self._sel.width() < 4.0 or self._sel.height() < 4.0:
                self._sel = QtCore.QRectF()
                self._toolbar.hide()
            else:
                self._position_toolbar()
                self._toolbar.show()
                self._toolbar.raise_()
            self.update()
            return
        if self._phase in ("move", "nw", "n", "ne", "e", "se", "s", "sw", "w"):
            self._phase = ""
            self._position_toolbar()
            self._toolbar.show()
            self._toolbar.raise_()
            self.update()
            return
        if self._phase == "annotate" and self._current is not None:
            cur = self._current
            self._current = None
            self._phase = ""
            kind = cur["kind"]
            valid = True
            if kind in ("rect", "ellipse"):
                valid = abs(cur["end"].x() - cur["start"].x()) >= 2 and abs(cur["end"].y() - cur["start"].y()) >= 2
            elif kind == "arrow":
                valid = math.hypot(cur["end"].x() - cur["start"].x(), cur["end"].y() - cur["start"].y()) >= 3
            elif kind in ("pen", "mosaic"):
                valid = bool(cur["points"])
            if valid:
                self._annotations.append(cur)
            self.update()

    # ---------------- 文本标注 ----------------
    def _start_text(self, pos: QtCore.QPointF):
        self._commit_text()
        self._edit.clear()
        self._edit.move(int(pos.x() + 3), int(pos.y() + 2))
        self._edit.resize(170, 28)
        self._edit.show()
        self._edit.raise_()
        self._edit.setFocus()

    def _commit_text(self):
        if not self._edit.isVisible():
            return
        txt = self._edit.text().strip()
        pos = self._edit.pos() - self._sel.topLeft().toPoint()
        self._edit.hide()
        if txt and self._has_selection():
            self._annotations.append({
                "kind": "text", "pos": QtCore.QPointF(pos), "text": txt,
                "color": ANNOTATION_COLOR, "width": 3,
            })
            self.update()

    def _cancel_text(self):
        self._edit.clear()
        self._edit.hide()
        self.setFocus()

    def eventFilter(self, obj, ev):
        if obj is self._edit and ev.type() == QtCore.QEvent.Type.KeyPress:
            if ev.key() == Qt.Key.Key_Escape:
                self._cancel_text()
                return True
            if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._commit_text()
                self.setFocus()
                return True
        return super().eventFilter(obj, ev)

    # ---------------- 标注绘制 ----------------
    def _draw_annotation(self, p: QtGui.QPainter, a: dict, sample_origin: QtCore.QPointF):
        kind = a.get("kind")
        color = QtGui.QColor(a.get("color") or ANNOTATION_COLOR)
        lw = max(1.0, float(a.get("width") or 3))
        pen = QtGui.QPen(color, lw)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if kind in ("rect", "ellipse"):
            r = QtCore.QRectF(a["start"], a["end"]).normalized()
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if kind == "rect":
                p.drawRect(r)
            else:
                p.drawEllipse(r)
        elif kind == "arrow":
            start, end = a["start"], a["end"]
            dx, dy = end.x() - start.x(), end.y() - start.y()
            length = math.hypot(dx, dy)
            if length < 1.0:
                return
            ux, uy = dx / length, dy / length
            px_, py_ = -uy, ux
            head = min(16.0, max(8.0, length * 0.35))
            back = QtCore.QPointF(end.x() - ux * head, end.y() - uy * head)
            p.setPen(pen)
            p.drawLine(start, back)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            tri = QtGui.QPolygonF([
                end,
                QtCore.QPointF(back.x() + px_ * head * 0.42, back.y() + py_ * head * 0.42),
                QtCore.QPointF(back.x() - px_ * head * 0.42, back.y() - py_ * head * 0.42),
            ])
            p.drawPolygon(tri)
        elif kind == "pen":
            pts = a.get("points") or []
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if len(pts) == 1:
                p.drawPoint(pts[0])
            elif len(pts) > 1:
                p.drawPolyline(QtGui.QPolygonF(pts))
        elif kind == "mosaic":
            brush = float(a.get("brush") or 20.0)
            for pt in a.get("points") or []:
                self._draw_mosaic_point(p, pt, brush, sample_origin)
        elif kind == "text":
            p.setFont(ui_font(16))
            p.setPen(color)
            p.drawText(a["pos"], a["text"])

    def _draw_mosaic_point(self, p: QtGui.QPainter, pt: QtCore.QPointF, brush: float,
                           sample_origin: QtCore.QPointF):
        radius = max(3.0, brush / 2.0)
        block = 10
        x0 = int(math.floor((pt.x() - radius) / block) * block)
        y0 = int(math.floor((pt.y() - radius) / block) * block)
        x1 = int(math.ceil((pt.x() + radius) / block) * block)
        y1 = int(math.ceil((pt.y() + radius) / block) * block)
        p.setPen(Qt.PenStyle.NoPen)
        for by in range(y0, y1, block):
            for bx in range(x0, x1, block):
                ccx, ccy = bx + block / 2.0, by + block / 2.0
                if (ccx - pt.x()) ** 2 + (ccy - pt.y()) ** 2 > radius ** 2:
                    continue
                gx = int(sample_origin.x() + ccx)
                gy = int(sample_origin.y() + ccy)
                if 0 <= gx < self._base_image.width() and 0 <= gy < self._base_image.height():
                    p.setBrush(self._base_image.pixelColor(gx, gy))
                    p.drawRect(QtCore.QRectF(bx, by, block, block))

    def _draw_annotations(self, p: QtGui.QPainter, annotations: list[dict], sample_origin: QtCore.QPointF):
        for a in annotations:
            self._draw_annotation(p, a, sample_origin)

    # ---------------- 绘制 ----------------
    def paintEvent(self, _ev):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.drawPixmap(0, 0, self._desktop)
        mask = QtGui.QColor(0, 0, 0, 120)
        if self._has_selection():
            path = QtGui.QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            path.addRect(QtCore.QRectF(self.rect()))
            path.addRect(self._sel)
            p.fillPath(path, mask)
            p.save()
            p.setClipRect(self._sel)
            p.translate(self._sel.topLeft())
            anns = list(self._annotations)
            if self._current is not None:
                anns.append(self._current)
            self._draw_annotations(p, anns, self._sel.topLeft())
            p.restore()
            border = QtGui.QPen(QtGui.QColor(ACCENT), 2.0)
            p.setPen(border)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self._sel.adjusted(0.5, 0.5, -0.5, -0.5))
            p.setBrush(QtGui.QColor("#ffffff"))
            p.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 1.6))
            for pt in self._handle_points().values():
                p.drawEllipse(pt, HANDLE_RADIUS, HANDLE_RADIUS)
            self._draw_size_label(p)
        else:
            p.fillRect(self.rect(), mask)
            p.setFont(ui_font(14, QtGui.QFont.Weight.Medium))
            text = "拖动鼠标选择截图区域 · Esc 取消"
            fm = QtGui.QFontMetrics(p.font())
            tw = fm.horizontalAdvance(text)
            box = QtCore.QRectF((self.width() - tw) / 2.0 - 18, 24, tw + 36, 38)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 170))
            p.drawRoundedRect(box, 19, 19)
            p.setPen(QtGui.QColor("#ffffff"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.end()

    def _draw_size_label(self, p: QtGui.QPainter):
        text = f"{int(round(self._sel.width()))} × {int(round(self._sel.height()))}"
        p.setFont(ui_font(11, QtGui.QFont.Weight.DemiBold))
        fm = QtGui.QFontMetricsF(p.font())
        w, h = fm.horizontalAdvance(text) + 16, 23
        x = self._sel.left()
        y = self._sel.top() - h - 5
        if y < 4:
            y = self._sel.top() + 6
        if x + w > self.width() - 4:
            x = self.width() - w - 4
        box = QtCore.QRectF(x, y, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 190))
        p.drawRoundedRect(box, 5, 5)
        p.setPen(QtGui.QColor("#ffffff"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _position_toolbar(self):
        self._toolbar.adjustSize()
        bw, bh = self._toolbar.width(), self._toolbar.height()
        x = int(self._sel.center().x() - bw / 2.0)
        y = int(self._sel.bottom() + 10)
        if y + bh > self.height() - 4:
            y = int(self._sel.top() - bh - 10)
        x = max(4, min(self.width() - bw - 4, x))
        y = max(4, min(self.height() - bh - 4, y))
        self._toolbar.move(x, y)

    # ---------------- 键盘与收尾 ----------------
    def keyPressEvent(self, ev):
        mods = ev.modifiers()
        key = ev.key()
        if key == Qt.Key.Key_Escape:
            if self._edit.isVisible():
                self._cancel_text()
            else:
                self._cancel()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._copy()
            return
        if mods & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_Z:
            self._undo()
            return
        if mods & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_S:
            self._save_dialog()
            return
        if mods & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_C:
            self._copy()
            return
        super().keyPressEvent(ev)

    def _undo(self):
        self._commit_text()
        if self._annotations:
            self._annotations.pop()
            self.update()

    def result_image(self) -> QtGui.QImage:
        self._commit_text()
        if not self._has_selection():
            return QtGui.QImage()
        rect = self._sel.toAlignedRect().intersected(QtCore.QRect(self.rect()))
        if rect.width() < 1 or rect.height() < 1:
            return QtGui.QImage()
        img = self._base_image.copy(rect)
        p = QtGui.QPainter(img)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        self._draw_annotations(p, list(self._annotations), self._sel.topLeft())
        p.end()
        return img

    def save_to(self, path: str) -> bool:
        img = self.result_image()
        if img.isNull():
            return False
        suffix = os.path.splitext(path)[1].lower()
        if not suffix:
            path += ".png"
        return bool(img.save(path))

    def _save_dialog(self):
        if not self._has_selection():
            return
        pics = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.PicturesLocation) or os.path.expanduser("~")
        default = os.path.join(pics, f"Wisland_截图_{time.strftime('%Y%m%d_%H%M%S')}.png")
        path, _filter = QtWidgets.QFileDialog.getSaveFileName(
            self, "保存截图", default, "PNG 图片 (*.png);;JPEG 图片 (*.jpg *.jpeg)")
        if not path:
            self.setFocus()
            return
        if not os.path.splitext(path)[1]:
            path += ".png"
        if self.save_to(path):
            self._finish("save", path)
        else:
            QtWidgets.QMessageBox.warning(self, "保存失败", "无法写入截图文件，请检查路径和磁盘空间。")
            self.setFocus()

    def _copy(self):
        img = self.result_image()
        if img.isNull():
            return
        QtGui.QGuiApplication.clipboard().setImage(img)
        self._finish("copy", "")

    def _cancel(self):
        self._finish("cancel", "")

    def _finish(self, action: str, detail: str):
        if self._finished:
            return
        self._finished = True
        if self._edit.isVisible():
            self._edit.hide()
        self._toolbar.hide()
        self.hide()
        self.done.emit(action, detail)
        self.close()

    def closeEvent(self, ev):
        if not self._finished:
            self._finished = True
            self.done.emit("cancel", "")
        super().closeEvent(ev)
