# -*- coding: utf-8 -*-
"""容器形态定义（Task 024）：按钮 / 胶囊 / 卡片。

- 按钮：3×3 格正圆，任何情况下不形变。
- 胶囊：3×7 格横向胶囊，左右两侧为半圆（正胶囊，不是圆角矩形）。
- 卡片：7×7 格，G2 连续曲线（超椭圆）圆角矩形。
- 更大卡片：先不受卡片形状变化影响，仅普通圆角矩形，尺寸单独定义。
网格数据读取开发者设置 dev.grid_step（默认 20px，1 格 = 1 个网格单位）。
"""
from __future__ import annotations

from PySide6 import QtCore, QtGui

from ..core.config import cfg
from .widgets import squircle_path

DEFAULT_GRID_STEP = 20
BUTTON_UNIT = (3, 3)      # 列 × 行
CAPSULE_UNIT = (7, 3)     # 横向：宽 7 格 × 高 3 格
CARD_UNIT = (7, 7)
DEFAULT_CARD_RADIUS = 56.0


def grid_step() -> int:
    """当前网格间距（px），来自 开发者设置 dev.grid_step，默认 20。"""
    try:
        step = int(cfg.get("dev.grid_step", DEFAULT_GRID_STEP))
    except Exception:  # noqa: BLE001
        step = DEFAULT_GRID_STEP
    return max(4, min(64, step))


def button_size(step: int | None = None) -> int:
    """按钮：3×3 格正圆（边长 = 3 格）。"""
    s = step or grid_step()
    return s * BUTTON_UNIT[0]


def capsule_size(step: int | None = None) -> tuple[int, int]:
    """胶囊：3×7 格横向胶囊，返回 (宽, 高) = (7 格, 3 格)。"""
    s = step or grid_step()
    return s * CAPSULE_UNIT[0], s * CAPSULE_UNIT[1]


def card_size(step: int | None = None) -> int:
    """卡片：7×7 格（边长 = 7 格）。"""
    s = step or grid_step()
    return s * CARD_UNIT[0]


def card_corner_radius() -> float:
    """7×7 卡片的 G2 圆角半径（读取 设置 → 外观 → 卡片）。"""
    try:
        return max(0.0, float(cfg.get("ui.card_radius_large", DEFAULT_CARD_RADIUS)))
    except Exception:  # noqa: BLE001
        return DEFAULT_CARD_RADIUS


def button_path(r: QtCore.QRectF) -> QtGui.QPainterPath:
    """按钮：正圆。"""
    path = QtGui.QPainterPath()
    path.addEllipse(r)
    return path


def capsule_path(r: QtCore.QRectF) -> QtGui.QPainterPath:
    """胶囊：横向、左右两侧半圆（半径 = 高度/2），不是圆角矩形。"""
    path = QtGui.QPainterPath()
    rect = QtCore.QRectF(r)
    h = rect.height()
    w = rect.width()
    if h <= 0 or w <= 0:
        return path
    if w <= h:
        path.addEllipse(rect)
        return path
    rad = h / 2.0
    path.moveTo(rect.left() + rad, rect.top())
    path.lineTo(rect.right() - rad, rect.top())
    path.arcTo(QtCore.QRectF(rect.right() - h, rect.top(), h, h), 90.0, -180.0)
    path.lineTo(rect.left() + rad, rect.bottom())
    path.arcTo(QtCore.QRectF(rect.left(), rect.top(), h, h), 270.0, -180.0)
    path.closeSubpath()
    return path


def card_path(r: QtCore.QRectF, rad: float | None = None) -> QtGui.QPainterPath:
    """卡片（7×7）：G2 连续曲线圆角矩形（超椭圆圆角）。"""
    if rad is None:
        rad = card_corner_radius()
    return squircle_path(r, rad)


def large_card_path(r: QtCore.QRectF, rad: float = 24.0) -> QtGui.QPainterPath:
    """更大的卡片：暂保持普通圆角矩形，尺寸单独定义。"""
    path = QtGui.QPainterPath()
    path.addRoundedRect(QtCore.QRectF(r), rad, rad)
    return path


__all__ = [
    "DEFAULT_GRID_STEP", "BUTTON_UNIT", "CAPSULE_UNIT", "CARD_UNIT",
    "grid_step", "button_size", "capsule_size", "card_size", "card_corner_radius",
    "button_path", "capsule_path", "card_path", "large_card_path",
]
