"""Temas Dark/Light (QSS) y utilidades de iconos vectoriales con qtawesome."""

from __future__ import annotations

import os
from dataclasses import dataclass

import qtawesome as qta
from PySide6.QtGui import QIcon


@dataclass(frozen=True)
class ThemePalette:
    name: str
    qss: str
    icon: str
    icon_muted: str
    accent: str
    danger: str
    on_primary: str


DARK_THEME = """
QMainWindow, QDialog {
    background-color: #0F172A;
    color: #F8FAFC;
}
QWidget {
    color: #F8FAFC;
}
#ScanToolbar {
    background-color: #1E293B;
    border-bottom: 1px solid #334155;
    padding: 3px 6px;
    spacing: 5px;
}
#ScanToolbarLabel, #SectionTitle {
    color: #CBD5E1;
    font-size: 12px;
    font-weight: 600;
}
#PanelTitle {
    font-size: 13px;
    font-weight: 700;
    color: #F8FAFC;
}
#MutedText {
    color: #94A3B8;
    font-size: 12px;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: #2563EB;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #3B82F6;
}
QComboBox QAbstractItemView {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid #334155;
    selection-background-color: #2563EB;
}
QPushButton {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 10px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #0F172A;
}
QPushButton:disabled {
    background-color: #1E293B;
    color: #64748B;
    border-color: #1E293B;
}
#PrimaryScanButton {
    background-color: #2563EB;
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
}
#PrimaryScanButton:hover {
    background-color: #3B82F6;
}
#PrimaryScanButton:disabled {
    background-color: #1E3A8A;
    color: #94A3B8;
}
#DangerButton {
    color: #FCA5A5;
    border-color: #7F1D1D;
}
#DangerButton:hover {
    background-color: #7F1D1D;
    color: #FFFFFF;
}
QSplitter {
    background-color: #0F172A;
}
QSplitter::handle {
    background-color: #1E293B;
    width: 4px;
}
QSplitter::handle:hover {
    background-color: #3B82F6;
}
QScrollArea, #DesktopViewport, #DesktopGridHost {
    background-color: #0F172A;
    border: none;
}
QListWidget {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListWidget::item {
    border-radius: 6px;
    padding: 5px 8px;
}
QListWidget::item:hover {
    background-color: #334155;
}
QListWidget::item:selected {
    background-color: #1D4ED8;
    color: #FFFFFF;
}
#PdfCard {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 10px;
}
#PdfCard:hover {
    border-color: #475569;
}
#PdfCard[selected="true"] {
    border: 2px solid #3B82F6;
    background-color: #172554;
}
#PdfCard[dropHover="true"] {
    border: 2px dashed #F59E0B;
    background-color: #451A03;
}
#PdfCardThumb {
    background-color: #0F172A;
    border: 1px solid #334155;
    border-radius: 6px;
}
#PageBadge {
    background-color: #334155;
    color: #E2E8F0;
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 500;
}
QMenu {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid #334155;
    padding: 4px;
}
QMenuBar {
    background-color: #0F172A;
    color: #CBD5E1;
    border-bottom: 1px solid #1E293B;
    padding: 2px 6px;
}
QMenuBar::item {
    background-color: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #1E293B;
    color: #F8FAFC;
}
QMenu::item {
    padding: 6px 18px 6px 10px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #2563EB;
}
QStatusBar {
    background-color: #1E293B;
    color: #CBD5E1;
    border-top: 1px solid #334155;
}
QGroupBox {
    border: 1px solid #334155;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: 600;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QCheckBox {
    spacing: 6px;
    color: #F8FAFC;
}
QPlainTextEdit, QTextEdit {
    background-color: #0F172A;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 6px;
}
"""

LIGHT_THEME = """
QMainWindow, QDialog {
    background-color: #F8FAFC;
    color: #0F172A;
}
QWidget {
    color: #0F172A;
}
#ScanToolbar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #E2E8F0;
    padding: 3px 6px;
    spacing: 5px;
}
#ScanToolbarLabel, #SectionTitle {
    color: #334155;
    font-size: 12px;
    font-weight: 600;
}
#PanelTitle {
    font-size: 13px;
    font-weight: 700;
    color: #0F172A;
}
#MutedText {
    color: #64748B;
    font-size: 12px;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: #2563EB;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #2563EB;
}
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    selection-background-color: #2563EB;
    selection-color: #FFFFFF;
}
QPushButton {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 5px 10px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
}
QPushButton:pressed {
    background-color: #E2E8F0;
}
QPushButton:disabled {
    background-color: #F8FAFC;
    color: #94A3B8;
    border-color: #E2E8F0;
}
#PrimaryScanButton {
    background-color: #2563EB;
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
}
#PrimaryScanButton:hover {
    background-color: #1D4ED8;
}
#PrimaryScanButton:disabled {
    background-color: #93C5FD;
    color: #F8FAFC;
}
#DangerButton {
    color: #DC2626;
    border-color: #FECACA;
}
#DangerButton:hover {
    background-color: #FEE2E2;
    border-color: #FCA5A5;
}
QSplitter {
    background-color: #F8FAFC;
}
QSplitter::handle {
    background-color: #E2E8F0;
    width: 4px;
}
QSplitter::handle:hover {
    background-color: #3B82F6;
}
QScrollArea, #DesktopViewport, #DesktopGridHost {
    background-color: #F8FAFC;
    border: none;
}
QListWidget {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListWidget::item {
    border-radius: 6px;
    padding: 5px 8px;
}
QListWidget::item:hover {
    background-color: #F1F5F9;
}
QListWidget::item:selected {
    background-color: #DBEAFE;
    color: #1E40AF;
}
#PdfCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
}
#PdfCard:hover {
    border-color: #CBD5E1;
}
#PdfCard[selected="true"] {
    border: 2px solid #2563EB;
    background-color: #EFF6FF;
}
#PdfCard[dropHover="true"] {
    border: 2px dashed #D97706;
    background-color: #FFFBEB;
}
#PdfCardThumb {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 6px;
}
#PageBadge {
    background-color: #F1F5F9;
    color: #475569;
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 500;
}
QMenu {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #E2E8F0;
    padding: 4px;
}
QMenuBar {
    background-color: #F8FAFC;
    color: #334155;
    border-bottom: 1px solid #E2E8F0;
    padding: 2px 6px;
}
QMenuBar::item {
    background-color: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #E2E8F0;
    color: #0F172A;
}
QMenu::item {
    padding: 6px 18px 6px 10px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #EFF6FF;
    color: #1D4ED8;
}
QStatusBar {
    background-color: #FFFFFF;
    color: #475569;
    border-top: 1px solid #E2E8F0;
}
QGroupBox {
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: 600;
    color: #334155;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QCheckBox {
    spacing: 6px;
    color: #0F172A;
}
QPlainTextEdit, QTextEdit {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 6px;
}
"""

THEMES: dict[str, ThemePalette] = {
    "light": ThemePalette(
        name="light",
        qss=LIGHT_THEME,
        icon="#1E293B",
        icon_muted="#64748B",
        accent="#2563EB",
        danger="#DC2626",
        on_primary="#FFFFFF",
    ),
    "dark": ThemePalette(
        name="dark",
        qss=DARK_THEME,
        icon="#E2E8F0",
        icon_muted="#94A3B8",
        accent="#60A5FA",
        danger="#FCA5A5",
        on_primary="#FFFFFF",
    ),
}


def get_palette(theme_name: str) -> ThemePalette:
    return THEMES.get(theme_name, THEMES["light"])


def get_icon(name: str, color: str) -> QIcon:
    """Genera un QIcon vectorial con qtawesome, manejando entornos sin escritura en Fonts."""
    try:
        return qta.icon(name, color=color)
    except PermissionError:
        prev_local = os.environ.pop("LOCALAPPDATA", None)
        try:
            return qta.icon(name, color=color)
        finally:
            if prev_local is not None:
                os.environ["LOCALAPPDATA"] = prev_local
