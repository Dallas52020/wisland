# -*- coding: utf-8 -*-
"""文件中转站：跨应用临时暂存 + 批量带出。

布局：工具栏（大单位行 0）+ 7×7 卡片网格（每行 5 张，最多显示 2 行，超出滚动）。
所有容器对齐网格与大对齐单位（3×3 格 + 间隔 1 格），页面高度随内容自适应。
"""
from __future__ import annotations

import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.bg import run_data_bg
from ...core.config import cfg
from ..containers import BIG_GAP_CELLS, BIG_PITCH_CELLS, capsule_path, card_path
from ..theme import G, W, icon_font, theme, ui_font
from ..widgets import Hoverable, Label, frosted_card, painter
from .base import Page

Qt = QtCore.Qt


def _fmt_size(n) -> str:
    try:
        n = float(n or 0)
    except Exception:  # noqa: BLE001
        return "--"
    if n < 1024:
        return f"{int(n)}B"
    for unit in ("KB", "MB", "GB"):
        n /= 1024.0
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}"
    return f"{n:.1f}GB"


def format_import_result(res: dict) -> str:
    """T09 R2: 统一批量加入反馈，逐项结果与实际磁盘状态一致。

    区分：完整复制 / 完整移动 / 已复制且源文件完整保留 / 已复制且源目录部分保留 /
    源文件发生变化 / 复制失败 / 跳过 / 索引失败 / 恢复失败。
    """
    res = res or {}
    added_n = len(res.get("added") or [])
    errors = list(res.get("errors") or [])
    warnings = list(res.get("warnings") or [])
    skipped = int(res.get("skipped_count") or len(res.get("skipped") or []))
    results = list(res.get("results") or [])
    action = str(res.get("action") or ("move" if int(res.get("moved") or 0) else "copy"))
    if results:
        def _st(name, code=None):
            out = [r for r in results if r.get("status") == name and (code is None or r.get("code") == code)]
            return out
        copied = len(_st("copied"))
        moved = len(_st("moved"))
        kept = len(_st("copied_source_kept"))
        partial_list = _st("copied_source_partial")
        changed_list = _st("source_changed")
        target_list = _st("target_invalid")
        failed_list = _st("failed")
        index_failed = len([r for r in failed_list if r.get("code") == "index_failed"])
        restore_failed = len([r for r in failed_list if r.get("code") == "restore_failed"])
        copy_failed = len(failed_list) - index_failed - restore_failed
        skipped_l = _st("skipped")
    else:
        # 兼容旧式结果字典（无逐项 results）
        moved = int(res.get("moved") or 0)
        copied = int(res.get("copied") or (added_n if action == "copy" else 0))
        kept = int(res.get("copied_source_kept") or res.get("copied_only") or 0)
        partial_list = []
        changed_list = []
        target_list = []
        index_failed = int(res.get("index_failed") or 0)
        restore_failed = int(res.get("restore_failed") or 0)
        failed_total = int(res.get("failed") or len(errors))
        copy_failed = max(0, failed_total - index_failed - restore_failed)
        skipped_l = list(res.get("skipped") or [])
    partial = len(partial_list)
    changed = len(changed_list)
    target_invalid = len(target_list)
    moved_any = (moved + kept + partial + changed + target_invalid) > 0
    parts: list = []
    if action == "move":
        if moved:
            parts.append(f"已移动 {moved} 项")
        if kept:
            parts.append(f"{kept} 项文件已复制，原文件未能移除")
        if partial:
            removed_n = sum(int(r.get("removed_files") or 0) for r in partial_list)
            kept_n = sum(int(r.get("kept_files") or 0) for r in partial_list)
            kept_d = sum(int(r.get("kept_dirs") or 0) for r in partial_list)
            extra = f"已移除 {removed_n} 个文件，保留 {kept_n} 个文件"
            if kept_d:
                extra += f"、{kept_d} 个目录"
            parts.append(f"{partial} 项文件夹已复制，源目录部分保留（{extra}）")
        if changed:
            with_copy = sum(1 for r in changed_list if r.get("item"))
            if with_copy == changed:
                parts.append(f"{changed} 项源文件发生变化，已保留原文件与副本")
            elif with_copy == 0:
                parts.append(f"{changed} 项源文件发生变化，已保留原文件")
            else:
                parts.append(f"{changed} 项源文件发生变化，已保留原文件（其中 {with_copy} 项副本已保留）")
        if target_invalid:
            tmsg = str((target_list[0] or {}).get("message") or "")
            parts.append(f"{target_invalid} 项目标副本校验失败，已保留源文件" + (f"（{tmsg}）" if tmsg else ""))
        if not moved and not parts:
            parts.append("未移动任何项")
        elif not moved:
            parts[0] = "未移动任何项，" + parts[0]
    else:
        if copied or added_n:
            parts.append(f"已复制 {copied or added_n} 项")
        if kept:
            parts.append(f"{kept} 项文件已复制，原文件未能移除")
        if partial:
            parts.append(f"{partial} 项文件夹已复制，源目录部分保留")
        if changed:
            parts.append(f"{changed} 项源文件发生变化，已保留原文件")
        if target_invalid:
            tmsg = str((target_list[0] or {}).get("message") or "")
            parts.append(f"{target_invalid} 项目标副本校验失败，已保留源文件" + (f"（{tmsg}）" if tmsg else ""))
    if copy_failed:
        msg = errors[0] if errors else ""
        parts.append(f"{copy_failed} 项未完成" + (f"：{msg}" if msg else ""))
    if index_failed:
        parts.append(f"{index_failed} 项索引失败，已保留原文件")
    if restore_failed:
        parts.append(f"{restore_failed} 项恢复失败，文件位于中转站目录")
    if skipped:
        parts.append(f"{skipped} 项已跳过")
    if parts:
        if not added_n and not moved and not kept and not partial and not changed and not skipped and copy_failed:
            first = errors[0] if errors else "没有可加入的项目"
            text = f"加入失败：{first}"
            if copy_failed > 1:
                text += f"（共 {copy_failed} 项未完成）"
            return text
        return "，".join(parts)
    if failed_total := int(res.get("failed") or len(errors)):
        return f"加入失败：{errors[0] if errors else '没有可加入的项目'}" + (f"（共 {failed_total} 项未完成）" if failed_total > 1 else "")
    if skipped:
        first = (res.get("skipped") or [""])[0]
        return f"已跳过 {skipped} 项" + (f"：{first}" if first else "")
    return ""


class StationCapsule(Hoverable):
    """3×7 横向胶囊按钮：图标 + 文字居中。"""
    def __init__(self, text: str, glyph: str = "", tip: str = "", parent=None):
        super().__init__(parent)
        self.text = text
        self.glyph = glyph
        if tip:
            self.setToolTip(tip)

    def set_text(self, t: str):
        if t != self.text:
            self.text = t
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(theme.card(1.0 + 0.6 * self._hover.x)))
        p.drawPath(capsule_path(r))
        p.setPen(theme.text(0.92))
        f = ui_font(12.5, W.Medium)
        fm = QtGui.QFontMetrics(f)
        text = fm.elidedText(self.text, Qt.TextElideMode.ElideRight, int(r.width() - 24))
        icon_w, gap = 16.0, 4.0
        total = (icon_w + gap if self.glyph else 0.0) + fm.horizontalAdvance(text)
        x = r.center().x() - total / 2.0
        if self.glyph:
            p.setFont(icon_font(14))
            p.drawText(QtCore.QRectF(x, r.y(), icon_w, r.height()), Qt.AlignmentFlag.AlignCenter, self.glyph)
            x += icon_w + gap
        p.setFont(f)
        p.drawText(QtCore.QRectF(x, r.y(), total, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class StationDropCard(QtWidgets.QWidget):
    """空状态全宽拖放卡片（10 大单位 × 2 大单位）。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        theme.changed.connect(self.update)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card(1.6))
        p.drawRoundedRect(r, 20, 20)
        pen = QtGui.QPen(theme.outline())
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setWidthF(1.2)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), 19, 19)
        cx, cy = r.center().x(), r.y()
        p.setPen(theme.text(0.55))
        p.setFont(icon_font(26))
        p.drawText(QtCore.QRectF(r.x(), cy + 18, r.width(), 34), Qt.AlignmentFlag.AlignCenter, G.STATION)
        p.setFont(ui_font(14, W.DemiBold))
        p.setPen(theme.text(0.92))
        p.drawText(QtCore.QRectF(r.x(), cy + 58, r.width(), 24), Qt.AlignmentFlag.AlignCenter,
                   "把文件 / 文件夹 / 图片 / 文本 / 链接拖到这里")
        p.setFont(ui_font(11.5))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x(), cy + 86, r.width(), 20), Qt.AlignmentFlag.AlignCenter,
                   "或点击上方「添加文件」「从剪贴板」 · 单文件与文件夹需小于 2GB")


class StationCard(Hoverable):
    """7×7 中转站条目卡片：预览/图标 + 名称 + 类型大小 + 选中标记；可拖出、双击复制、右键菜单。"""
    activated = QtCore.Signal()

    def __init__(self, item: dict, service, parent=None):
        super().__init__(parent)
        self.item = dict(item)
        self.service = service
        self.selected = False
        self._drag_start = None
        self._dragging = False
        self._pm: QtGui.QPixmap | None = None
        self._load_preview()
        self.setToolTip(self._tooltip())

    def _file(self):
        p = self.service.file_path(self.item)
        return p if p is not None and p.exists() else None

    def _load_preview(self):
        kind = self.item.get("kind")
        path = self._file()
        if kind == "image" and path is not None and path.is_file():
            reader = QtGui.QImageReader(str(path))
            sz = reader.size()
            if sz.isValid() and sz.width() > 0 and sz.height() > 0:
                scale = min(236.0 / sz.width(), 152.0 / sz.height(), 1.0)
                reader.setScaledSize(QtCore.QSize(max(1, int(sz.width() * scale)), max(1, int(sz.height() * scale))))
            img = reader.read()
            if not img.isNull():
                self._pm = QtGui.QPixmap.fromImage(img)
        elif kind in ("file", "folder") and path is not None:
            try:
                ic = QtWidgets.QFileIconProvider().icon(QtCore.QFileInfo(str(path)))
                if not ic.isNull():
                    self._pm = ic.pixmap(48, 48)
            except Exception:  # noqa: BLE001
                self._pm = None

    def _title(self) -> str:
        kind = self.item.get("kind")
        if kind in ("file", "image", "folder"):
            return self.item.get("name") or "未命名"
        txt = " ".join((self.item.get("text") or "").split())
        return txt or self.item.get("name") or ""

    def _meta(self) -> str:
        kind = self.item.get("kind")
        if kind == "image":
            return f"图片 · {_fmt_size(self.item.get('size'))}"
        if kind == "file":
            return f"文件 · {_fmt_size(self.item.get('size'))}"
        if kind == "folder":
            return f"文件夹 · {_fmt_size(self.item.get('size'))}"
        if kind == "link":
            return "链接"
        return f"文本 · {len(self.item.get('text') or '')}字"

    def _tooltip(self) -> str:
        t = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.item.get("added_at", 0)))
        return f"{self._title()}\n{self._meta()} · {t}"

    def set_selected(self, on: bool):
        if bool(on) != self.selected:
            self.selected = bool(on)
            self.update()

    # ---------- 拖出 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_start = e.globalPosition().toPoint()
            self._dragging = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_start is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            d = e.globalPosition().toPoint() - self._drag_start
            if not self._dragging and (abs(d.x()) > 4 or abs(d.y()) > 4):
                self._dragging = True
                self._drag_start = None
                self._press.to(0)
                self._kick()
                self._start_drag()
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._dragging:
            self._dragging = False
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.activated.emit()
            e.accept()

    def _drag_mime(self) -> QtCore.QMimeData | None:
        mime = QtCore.QMimeData()
        kind = self.item.get("kind")
        if kind in ("file", "image", "folder"):
            p = self._file()
            if p is None:
                return None
            mime.setUrls([QtCore.QUrl.fromLocalFile(str(p))])
        else:
            mime.setText(self.item.get("text") or "")
        return mime

    def _start_drag(self):
        mime = self._drag_mime()
        if mime is None:
            return
        drag = QtGui.QDrag(self)
        drag.setMimeData(mime)
        drag.exec(QtCore.Qt.DropAction.CopyAction)
        self._dragging = False
        self._press.to(0)
        self._kick()

    # ---------- 绘制 ----------
    def _draw_wrapped(self, p, rect: QtCore.QRectF, text: str, font, max_lines: int):
        p.setFont(font)
        fm = QtGui.QFontMetrics(font)
        ls = fm.lineSpacing()
        lines = max(1, int(rect.height() // ls))
        lines = min(lines, max_lines)
        out, cur = [], ""
        for ch in text:
            if fm.horizontalAdvance(cur + ch) > rect.width():
                out.append(cur)
                cur = ch
                if len(out) >= lines:
                    break
            else:
                cur += ch
        if len(out) < lines and cur:
            out.append(cur)
        if len(out) == lines and len("".join(out)) < len(text):
            out[-1] = fm.elidedText(out[-1] + "…", Qt.TextElideMode.ElideRight, int(rect.width()))
        for i, line in enumerate(out[:lines]):
            p.drawText(QtCore.QRectF(rect.x(), rect.y() + i * ls, rect.width(), ls),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        frosted_card(p, r, 56.0, boost=0.12 * self._hover.x + (0.05 if self.selected else 0.0))
        if self.selected:
            p.setPen(QtGui.QPen(QtGui.QColor("#4f8cff"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(card_path(r))
        kind = self.item.get("kind")
        body = QtCore.QRectF(r.x() + 10, r.y() + 10, r.width() - 20, 76)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.track())
        p.drawRoundedRect(body, 12, 12)
        if kind == "image" and self._pm is not None:
            clip = QtGui.QPainterPath()
            clip.addRoundedRect(body, 12, 12)
            p.save()
            p.setClipPath(clip)
            img = self._pm.scaled(body.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(body.center().x() - img.width() / 2), int(body.center().y() - img.height() / 2), img)
            p.restore()
        elif kind in ("file", "folder") and self._pm is not None:
            p.drawPixmap(int(body.center().x() - self._pm.width() / 2),
                         int(body.center().y() - self._pm.height() / 2), self._pm)
        elif kind == "text":
            p.setPen(theme.text(0.88))
            inner = body.adjusted(7, 5, -7, -5)
            self._draw_wrapped(p, inner, " ".join((self.item.get("text") or "").split()), ui_font(10.5), 5)
        elif kind == "link":
            p.setPen(theme.text(0.8))
            p.setFont(icon_font(24))
            p.drawText(QtCore.QRectF(body.x(), body.y() + 6, body.width(), 30), Qt.AlignmentFlag.AlignCenter, G.GLOBE)
            p.setPen(theme.text(0.75))
            url = (self.item.get("text") or "").strip()
            self._draw_wrapped(p, body.adjusted(8, 38, -8, -4), url, ui_font(10), 2)
        else:
            p.setPen(theme.text(0.55))
            p.setFont(icon_font(30))
            p.drawText(body, Qt.AlignmentFlag.AlignCenter, G.IMAGE if kind == "image" else G.STATION)
        # 名称 + 元信息
        p.setPen(theme.text(0.96))
        p.setFont(ui_font(11.5, W.DemiBold))
        fm = QtGui.QFontMetrics(p.font())
        title = fm.elidedText(self._title(), Qt.TextElideMode.ElideRight, int(r.width() - 24))
        p.drawText(QtCore.QRectF(r.x() + 12, r.y() + 92, r.width() - 24, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        p.setPen(theme.text3())
        p.setFont(ui_font(10))
        p.drawText(QtCore.QRectF(r.x() + 12, r.y() + 110, r.width() - 24, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._meta())
        # 右上角选中圆点
        c = QtCore.QPointF(r.right() - 16, r.y() + 16)
        if self.selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor("#4f8cff"))
            p.drawEllipse(c, 10, 10)
            p.setPen(QtGui.QColor("white"))
            p.setFont(icon_font(10))
            p.drawText(QtCore.QRectF(c.x() - 10, c.y() - 10, 20, 20), Qt.AlignmentFlag.AlignCenter, G.CHECK)
        else:
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 80), 1.2))
            p.setBrush(QtGui.QColor(0, 0, 0, 70))
            p.drawEllipse(c, 10, 10)


class StationGrid(QtWidgets.QWidget):
    """卡片网格容器：每行 5 张，最多显示 2 行高度，超出整页内部滚轮滚动。"""
    COLS = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cards: list[StationCard] = []
        self.scroll = 0.0
        self._st = 20
        self._content_h = 0.0
        self.setMouseTracking(True)

    def set_step(self, st: int):
        self._st = st

    def set_cards(self, cards: list[StationCard], st: int):
        self.cards = list(cards)
        self._st = st
        self.scroll = 0.0
        for c in self.cards:
            c.show()
        self.relayout()

    def _pitch(self) -> int:
        return 8 * self._st   # 7 格卡片 + 1 格间隔

    def relayout(self):
        st = self._st
        pitch = self._pitch()
        rows = (len(self.cards) + self.COLS - 1) // self.COLS
        self._content_h = float(rows * pitch - st) if rows else 0.0
        max_scroll = max(0.0, self._content_h - self.height())
        self.scroll = max(0.0, min(self.scroll, max_scroll))
        for i, c in enumerate(self.cards):
            col, row = i % self.COLS, i // self.COLS
            c.setFixedSize(st * 7, st * 7)
            c.move(col * pitch, int(row * pitch - self.scroll))
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.pixelDelta().y()
        if not d:
            e.ignore()
            return
        max_scroll = max(0.0, self._content_h - self.height())
        if max_scroll <= 0:
            e.ignore()
            return
        self.scroll = max(0.0, min(self.scroll - d / 120.0 * 56.0, max_scroll))
        self.relayout()
        e.accept()

    def paintEvent(self, e):
        max_scroll = max(0.0, self._content_h - self.height())
        if max_scroll <= 0:
            return
        p = painter(self)
        h = float(self.height())
        view_h = max(20.0, h * h / max(1.0, self._content_h))
        y = (h - view_h) * (self.scroll / max_scroll) if max_scroll > 0 else 0.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.hover())
        p.drawRoundedRect(QtCore.QRectF(self.width() - 3, y, 3, view_h), 1.5, 1.5)


class _ConfirmBtn(Hoverable):
    """确认弹窗按钮：横向胶囊；危险操作为红色实心。"""
    GROW = 0.0

    def __init__(self, text: str, danger: bool = False, parent=None):
        super().__init__(parent)
        self.text = text
        self.danger = danger
        self.setFixedSize(112 if len(text) > 2 else 96, 40)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        hv = max(0.0, min(1.0, self._hover.x))
        p.setPen(Qt.PenStyle.NoPen)
        if self.danger:
            p.setBrush(QtGui.QColor(255, 69 + int(16 * hv), 58 + int(12 * hv)))
        else:
            p.setBrush(theme.card(1.6 + 1.2 * hv))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        if not self.danger:
            p.setPen(QtGui.QPen(theme.rim_top(), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), (r.height() - 1) / 2, (r.height() - 1) / 2)
        p.setFont(ui_font(13, W.Medium))
        p.setPen(QtGui.QColor("white") if self.danger else theme.text(0.95))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text)


class _ConfirmIcon(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 44)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(255, 69, 58, 40))
        p.drawEllipse(r)
        p.setFont(icon_font(20))
        p.setPen(QtGui.QColor("#ff453a"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, G.TRASH)


class ConfirmDialog(QtWidgets.QDialog):
    """STATION_CONFIRM: 中转站删除/清空确认弹窗——自绘主题弹窗、始终置顶、模态。"""
    def __init__(self, title: str, message: str, confirm_text: str = "删除", parent=None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("中转站")
        self.setModal(True)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setFixedSize(400, 178)
        self._title = title
        self._message = message
        self.title_label = Label(title, 15, W.DemiBold)
        self.msg_label = QtWidgets.QLabel(message)
        self.msg_label.setWordWrap(True)
        self.msg_label.setFont(ui_font(12.5))
        self.msg_label.setStyleSheet(f"color:{theme.qss_color(theme.text2())};background:transparent;")
        self.cancel_btn = _ConfirmBtn("取消", False)
        self.ok_btn = _ConfirmBtn(confirm_text, True)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)
        top = QtWidgets.QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(14)
        top.addWidget(_ConfirmIcon(), 0, Qt.AlignmentFlag.AlignTop)
        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        col.addWidget(self.title_label)
        col.addWidget(self.msg_label)
        col.addStretch(1)
        top.addLayout(col, 1)
        btns = QtWidgets.QHBoxLayout()
        btns.setContentsMargins(0, 0, 0, 0)
        btns.setSpacing(10)
        btns.addStretch(1)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.ok_btn)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(14)
        lay.addLayout(top, 1)
        lay.addLayout(btns)
        self.ok_btn.setFocus()

    def paintEvent(self, e):
        p = painter(self)
        bg = theme.menu_qss()[0]
        c = QtGui.QColor(28, 28, 32, 250)
        try:
            parts = bg.replace("rgba(", "").replace(")", "").split(",")
            c = QtGui.QColor(int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]))
        except Exception:  # noqa: BLE001
            pass
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QtGui.QPen(theme.rim_top(), 1))
        p.setBrush(c)
        p.drawRoundedRect(r, 24, 24)

    def showEvent(self, e):
        super().showEvent(e)
        scr = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.center().x() - self.width() // 2, g.center().y() - self.height() // 2)
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.accept()
            return
        super().keyPressEvent(e)

    @classmethod
    def ask(cls, title: str, message: str, confirm_text: str = "删除") -> bool:
        dlg = cls(title, message, confirm_text)
        return dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted


class FileStationPage(Page):
    key, glyph, title, height = "station", G.STATION, "中转站", 220  # STATION_ENTRY: 文件中转站入口页
    auto_fit = True   # PAGE_AUTO_FIT: 通用内容高度检测（工具栏 + 可见卡片区）

    def __init__(self, ctx=None):
        super().__init__(ctx)
        self.svc = ctx.station
        self._items: list[dict] = []
        self._cards: dict[str, StationCard] = {}
        self._selected: set[str] = set()
        self._dirty = True
        self._last_count = 0
        self._seen_initial = False
        self._flash_text = ""
        self._flash_timer = QtCore.QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._clear_flash)

        st = self._grid_step()
        self.add_btn = StationCapsule("添加文件", G.ADD, "选择文件加入中转站（单文件需小于 2GB）", self)
        self.add_btn.clicked.connect(self._add_files)
        self.clip_btn = StationCapsule("从剪贴板", G.CLIP, "把当前剪贴板内容收进中转站", self)
        self.clip_btn.clicked.connect(self._import_clipboard)
        self.clear_btn = StationCapsule("清空", G.TRASH, "清空 / 删除所选", self)
        self.clear_btn.clicked.connect(self._clear_or_delete)
        self.status = Label("", 11.5, level=3, parent=self)
        self.status.setFixedHeight(st)
        self.empty = StationDropCard(self)
        self.grid = StationGrid(self)
        self.grid.hide()
        theme.changed.connect(self._on_theme)
        self.svc.changed.connect(self._on_service_changed)
        self._place_layout()
        self._refresh()

    # ---------------- 布局 ----------------
    def _grid_step(self) -> int:
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:  # noqa: BLE001
            return 20

    def _bounds_cols(self, st: int) -> tuple[int, int]:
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
        st = self._grid_step()
        pitch = BIG_PITCH_CELLS * st
        cols, ox = self._bounds_cols(st)
        cw, ch = st * 7, st * 3
        for b, col in ((self.add_btn, 0), (self.clip_btn, 2), (self.clear_btn, max(0, cols - 2))):
            if b.width() != cw or b.height() != ch:
                b.setFixedSize(cw, ch)
            b.move(ox + col * pitch, 0)
        self.status.setFixedHeight(st)
        sx = ox + 4 * pitch
        sw = max(st, (cols - 2 - 4) * pitch - st)
        self.status.setGeometry(sx, st, sw, st)

        content_w = max(st, cols * pitch - st)
        card_top = pitch
        n = len(self._items)
        rows = (n + StationGrid.COLS - 1) // StationGrid.COLS
        vis_rows = min(max(1, rows), 2)
        content_h = vis_rows * (st * 7) + (vis_rows - 1) * st
        self.empty.setGeometry(ox, card_top, content_w, st * 7)
        self.grid.set_step(st)
        self.grid.setGeometry(ox, card_top, content_w, content_h)
        if n > 0:
            self.empty.hide()
            self.grid.show()
            self.grid.relayout()
        else:
            self.grid.hide()
            self.empty.show()
        total = card_top + (content_h if n > 0 else st * 7)
        self.set_height(total)

    # ---------------- 数据刷新 ----------------
    def _on_theme(self):
        self.empty.update()
        for c in self._cards.values():
            c.update()
        self._update_actions()

    def _on_service_changed(self):
        self._dirty = True
        if self.active:
            self._refresh()

    def _refresh(self):
        self._dirty = False
        items = self.svc.items()
        self._items = items
        ids = {i["id"] for i in items}
        self._selected &= ids
        st = self._grid_step()
        for c in self._cards.values():
            c.setParent(None)
            c.deleteLater()
        self._cards = {}
        cards: list[StationCard] = []
        for it in items:
            iid = it["id"]
            c = StationCard(it, self.svc, parent=self.grid)
            c.setFixedSize(st * 7, st * 7)
            c.set_selected(iid in self._selected)
            c.clicked.connect(lambda iid=iid: self._toggle_select(iid))
            c.activated.connect(lambda iid=iid: self._copy_item(iid))
            c.right_clicked.connect(lambda iid=iid: self._card_menu(iid))
            self._cards[iid] = c
            cards.append(c)
        self.grid.set_cards(cards, st)
        self._place_layout()
        self._update_actions()
        # 数量提醒（不自动删除）
        from ...services.station import warn_count
        n = len(items)
        wc = warn_count()
        if self._seen_initial:
            if n >= wc and self._last_count < wc:
                self._notice(f"中转站已有 {n} 项，建议清理")
        else:
            self._seen_initial = True
        self._last_count = n

    def _update_actions(self):
        sel = len(self._selected)
        self.clear_btn.set_text("删除所选" if sel else "清空")
        from ...services.station import warn_count
        n = len(self._items)
        warn = n >= warn_count()
        if self._flash_text:
            text = self._flash_text
            color = QtGui.QColor("#30d158") if not warn else QtGui.QColor("#ff9f0a")
        elif warn:
            text = f"中转站已有 {n} 项，建议清理" + (f" · 已选 {sel} 项" if sel else "")
            color = QtGui.QColor("#ff9f0a")
        elif n == 0:
            text, color = "", None
        elif sel:
            text, color = f"共 {n} 项 · 已选 {sel} 项", None
        else:
            text, color = f"共 {n} 项", None
        self.status.setText(text)
        self.status.set_color(color)
        self.status.update()

    def _flash_status(self, text: str, ms: int = 1600):
        self._flash_text = text
        self._update_actions()
        self._flash_timer.start(ms)

    def _clear_flash(self):
        self._flash_text = ""
        self._update_actions()

    def _notice(self, text: str, duration: float = 2.8):
        self._flash_status(text, 2000)
        isl = getattr(self.ctx, "island", None)
        if isl is not None:
            try:
                isl.activity({"glyph": G.STATION, "title": "中转站", "sub": str(text)[:80]}, duration)
            except Exception:  # noqa: BLE001
                pass

    def on_show(self):
        super().on_show()
        self._place_layout()
        if self._dirty:
            self._refresh()

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._place_layout)

    # ---------------- 选择 ----------------
    def _toggle_select(self, iid: str):
        if iid in self._selected:
            self._selected.discard(iid)
        else:
            self._selected.add(iid)
        c = self._cards.get(iid)
        if c is not None:
            c.set_selected(iid in self._selected)
        self._update_actions()

    # ---------------- 加入 ----------------
    def _add_files(self):
        isl = getattr(self.ctx, "island", None)
        if isl is not None:
            isl.locks.add("dialog")
        try:
            paths, _ = QtWidgets.QFileDialog.getOpenFileNames(None, "添加文件到中转站", "", "所有文件 (*.*)")
        finally:
            if isl is not None:
                isl.locks.discard("dialog")
        if paths:
            self.import_paths(paths, move=False)

    def import_paths(self, paths, move: bool = False):
        paths = [str(p) for p in (paths or []) if p]
        if not paths:
            return
        run_data_bg(self.svc.add_paths, paths, move, on_done=self._on_add_done, on_error=self._on_add_err)

    def _on_add_done(self, res: dict):
        text = format_import_result(res or {})
        if text:
            self._notice(text, 3.8)
        self._refresh()

    def _on_add_err(self, err):
        self._notice(f"加入失败：{err}", 3.2)
        self._refresh()

    @staticmethod
    def _drop_image_from_mime(mime):
        """从拖入数据中提取图片（支持 QImage / QPixmap / 原始图片字节）。"""
        if mime is None:
            return None
        try:
            if mime.hasImage():
                data = mime.imageData()
                if isinstance(data, QtGui.QImage):
                    return data
                if hasattr(data, "toImage"):
                    return data.toImage()
                if isinstance(data, (bytes, bytearray)):
                    img = QtGui.QImage.fromData(bytes(data))
                    if not img.isNull():
                        return img
            for fmt in mime.formats():
                f = str(fmt).lower()
                if ("image" in f or f in ("png", "dib", "dibv5", "bitmap", "application/x-qt-image")
                        or "filecontents" in f):
                    raw = mime.data(fmt)
                    if raw:
                        img = QtGui.QImage.fromData(bytes(raw))
                        if not img.isNull():
                            return img
        except Exception:  # noqa: BLE001
            pass
        return None

    def import_image(self, img, name=None):
        """将已有 QImage 暂存为 PNG（中转站图片、截图复制共用）。"""
        if img is None or img.isNull():
            self._notice("图片为空")
            return False
        name = name or f"图片_{time.strftime('%Y%m%d_%H%M%S')}.png"

        def _done(_it):
            self._notice("已收进图片")
            self._refresh()

        def _err(e):
            self._notice(f"加入失败：{e}", 3.2)
            self._refresh()

        run_data_bg(self.svc.add_image, img, name, on_done=_done, on_error=_err)
        return True

    def import_drop_image(self, mime, name=None):
        """聊天窗口图片直接拖入灵动岛时暂存为 PNG。"""
        img = self._drop_image_from_mime(mime)
        if img is None or img.isNull():
            self._notice("未识别到可暂存的图片")
            return False
        return self.import_image(img, name or f"拖动图片_{time.strftime('%Y%m%d_%H%M%S')}.png")

    def import_drop_urls(self, urls, move: bool = False):
        """外部文件拖入岛上的入口（由 Island.dropEvent 调用）。"""
        local, links = [], []
        for u in urls or []:
            if not isinstance(u, QtCore.QUrl):
                try:
                    u = QtCore.QUrl(str(u))
                except Exception:  # noqa: BLE001
                    continue
            if u.isLocalFile():
                local.append(u.toLocalFile())
            elif u.toString().strip():
                links.append(u.toString().strip())
        if local:
            self.import_paths(local, move=move)
        if links:
            n = 0
            for link in links:
                if self.svc.add_text(link, "link") is not None:
                    n += 1
            if n:
                self._notice(f"已加入 {n} 个链接")

    def _import_clipboard(self):
        cb = QtGui.QGuiApplication.clipboard()
        mime = cb.mimeData()
        if mime is None:
            self._notice("剪贴板没有可收进的内容")
            return
        if mime.hasUrls():
            self.import_drop_urls(mime.urls(), move=False)
            return
        if mime.hasImage():
            img = cb.image()
            if img.isNull():
                self._notice("剪贴板图片无效")
                return
            run_data_bg(self.svc.add_image, img, None, on_done=lambda it: (self._notice("已收进图片"), self._refresh()),
                   on_error=lambda e: (self._notice(f"加入失败：{e}", 3.2), self._refresh()))
            return
        if mime.hasText():
            txt = cb.text()
            if txt and txt.strip():
                if self.svc.add_text(txt) is not None:
                    self._notice("已收进剪贴板文本")
                else:
                    self._notice("剪贴板没有可收进的内容")
            else:
                self._notice("剪贴板没有可收进的内容")
            return
        self._notice("剪贴板没有可收进的内容")

    # ---------------- 取出 / 复制 / 删除 ----------------
    def _copy_item(self, iid: str):
        item = self.svc.get(iid)
        if not item:
            return
        kind = item.get("kind")
        mime = QtCore.QMimeData()
        try:
            if kind in ("file", "image", "folder"):
                p = self.svc.file_path(item)
                if p is None or not p.exists():
                    self._notice("文件已不存在")
                    return
                mime.setUrls([QtCore.QUrl.fromLocalFile(str(p))])
                if kind == "image" and p.is_file():
                    img = QtGui.QImage(str(p))
                    if not img.isNull():
                        mime.setImageData(img)
                elif kind == "file":
                    mime.setText(str(p))
            else:
                mime.setText(item.get("text") or "")
            QtGui.QGuiApplication.clipboard().setMimeData(mime)
            self._flash_status("已复制到剪贴板")
        except Exception as e:  # noqa: BLE001
            self._notice(f"复制失败：{e}")

    def _open_item(self, item: dict):
        kind = item.get("kind")
        if kind in ("file", "image", "folder"):
            p = self.svc.file_path(item)
            if p is not None and p.exists():
                QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(p)))
        elif kind == "link":
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(item.get("text") or ""))

    def _reveal_item(self, item: dict):
        p = self.svc.file_path(item)
        if p is not None and p.exists():
            QtCore.QProcess.startDetached("explorer.exe", ["/select,", os.path.normpath(str(p))])

    def _card_menu(self, iid: str):
        item = self.svc.get(iid)
        if not item:
            return
        from .system import styled_menu
        m = styled_menu(self)
        a = m.addAction("复制到剪贴板")
        a.triggered.connect(lambda: self._copy_item(iid))
        kind = item.get("kind")
        if kind in ("file", "image", "folder", "link"):
            a = m.addAction("打开")
            a.triggered.connect(lambda item=item: self._open_item(item))
        if kind in ("file", "image", "folder"):
            a = m.addAction("打开所在文件夹")
            a.triggered.connect(lambda item=item: self._reveal_item(item))
        m.addSeparator()
        a = m.addAction("删除")
        a.triggered.connect(lambda: self.svc.remove([iid]))
        isl = getattr(self.ctx, "island", None)
        if isl is not None:
            isl.locks.add("menu")
            m.aboutToHide.connect(lambda: isl.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def _clear_or_delete(self):
        ids = list(self._selected)
        if ids:
            title = "删除所选"
            msg = f"将删除选中的 {len(ids)} 项内容，删除后无法恢复。"
            ok_text = "删除"
        else:
            if not self._items:
                return
            title = "清空中转站"
            msg = f"将清空中转站中的全部 {len(self._items)} 项内容，清空后无法恢复。"
            ok_text = "清空"
        isl = getattr(self.ctx, "island", None)
        if isl is not None:
            isl.locks.add("dialog")
        try:
            ok = ConfirmDialog.ask(title, msg, ok_text)
        finally:
            if isl is not None:
                isl.locks.discard("dialog")
        if not ok:
            return
        if ids:
            self.svc.remove(ids)
            self._selected.clear()
        else:
            self.svc.clear()
            self._selected.clear()
        rr = getattr(self.svc, "last_remove_result", None) or {}
        failed = rr.get("failed") or []
        if failed:
            reason = str(failed[0].get("reason") or "无法删除")
            self._notice(f"删除未完成：{reason}（{len(failed)} 项已保留在索引）", 3.8)
        elif not rr.get("index_saved", True):
            self._notice("中转站索引保存失败：索引记录已保留，可重试清理", 3.8)
        self._refresh()
