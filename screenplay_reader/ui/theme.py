"""Dark theme (Fusion style + palette + a small stylesheet)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

BG = "#16181d"
SURFACE = "#1e2128"
SURFACE_2 = "#262a33"
BORDER = "#323743"
TEXT = "#e6e8ee"
MUTED = "#9aa3b2"
ACCENT = "#f0a63a"
ACCENT_2 = "#5aa9ff"
DANGER = "#ff6b6b"
OK = "#5fd38d"

KIND_COLORS = {
    "dialogue": QColor(240, 166, 58),
    "narration": QColor(90, 169, 255),
    "scene": QColor(95, 211, 141),
    "parenthetical": QColor(190, 140, 255),
}

STYLESHEET = f"""
QWidget {{ color: {TEXT}; font-size: 10pt; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; background: {SURFACE}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 7px 12px; border: none;
               border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 6px; margin-top: 14px; padding: 10px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {MUTED}; }}
QPushButton, QToolButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px;
                            padding: 5px 10px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {BORDER}; }}
QToolButton:checked {{ background: #3b3222; border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton:disabled, QToolButton:disabled {{ color: #5c6370; }}
QPushButton#primary, QToolButton#primary {{ background: {ACCENT}; color: #1a1205; border: none; font-weight: 600; }}
QPushButton#primary:hover, QToolButton#primary:hover {{ background: #ffb752; }}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{ background: {SURFACE_2}; border: 1px solid {BORDER};
    border-radius: 5px; padding: 4px 6px; selection-background-color: {ACCENT}; selection-color: #000; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER};
    selection-background-color: {ACCENT}; selection-color: #000; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QProgressBar {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 4px; height: 8px;
               text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT_2}; border-radius: 3px; }}
QTableWidget, QTreeWidget, QListWidget {{ background: {SURFACE}; alternate-background-color: {SURFACE_2};
    gridline-color: {BORDER}; border: 1px solid {BORDER}; border-radius: 4px; }}
QHeaderView::section {{ background: {SURFACE_2}; color: {MUTED}; border: none; border-right: 1px solid {BORDER};
    padding: 4px 6px; }}
QTableWidget::item:selected {{ background: #3b3222; color: {TEXT}; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: {BG}; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; min-height: 30px; border-radius: 5px; }}
QScrollBar:horizontal {{ background: {BG}; height: 11px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; min-width: 30px; border-radius: 5px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QMenuBar {{ background: {BG}; }}
QMenuBar::item:selected {{ background: {SURFACE_2}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; }}
QMenu::item:selected {{ background: {SURFACE_2}; }}
QSplitter::handle {{ background: {BG}; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#speaker {{ font-size: 20pt; font-weight: 700; }}
QLabel#sentence {{ font-size: 12pt; padding: 8px; background: {SURFACE_2}; border-radius: 6px; }}
QLabel#banner {{ background: #3a2f1a; color: #ffd28a; border: 1px solid #6b5326; border-radius: 6px; padding: 6px 8px; }}
QLabel#error {{ background: #3a1d1d; color: #ffb3b3; border: 1px solid #6b2a2a; border-radius: 6px; padding: 6px 8px; }}
QFrame#card {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; }}
QFrame#bottom {{ background: {SURFACE}; border-top: 1px solid {BORDER}; }}
QCheckBox::indicator {{ width: 15px; height: 15px; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG))
    pal.setColor(QPalette.WindowText, QColor(TEXT))
    pal.setColor(QPalette.Base, QColor(SURFACE))
    pal.setColor(QPalette.AlternateBase, QColor(SURFACE_2))
    pal.setColor(QPalette.ToolTipBase, QColor(SURFACE_2))
    pal.setColor(QPalette.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor(SURFACE_2))
    pal.setColor(QPalette.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.HighlightedText, QColor("#000000"))
    pal.setColor(QPalette.PlaceholderText, QColor(MUTED))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#5c6370"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#5c6370"))
    app.setPalette(pal)
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)
