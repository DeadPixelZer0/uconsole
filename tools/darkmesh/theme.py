"""Cyberdeck Tactical Themes & QSS Generator for DARKMESH v2."""

from __future__ import annotations

FONT_MONO = "Fira Code"
FONT_SANS = "DejaVu Sans"

THEMES: dict[str, dict[str, str]] = {
    "darksec": {
        "label": "DARKSEC CRIMSON",
        "bg_deep": "#06090f",
        "bg_main": "#0a1019",
        "bg_rail": "#070c14",
        "bg_panel": "#0f1724",
        "bg_elevated": "#162233",
        "bg_input": "#0b121d",
        "border": "#1e2e43",
        "border_hi": "#2f4663",
        "text": "#e2ecf6",
        "text_dim": "#7f96b2",
        "text_muted": "#4b617a",
        "crimson": "#ff425a",
        "crimson_dark": "#8c1a2d",
        "crimson_soft": "#ff6e80",
        "cyan": "#5ff2ce",
        "cyan_bright": "#92ffe4",
        "cyan_dark": "#12423c",
        "amber": "#ffb454",
        "amber_dark": "#523514",
        "green": "#3de88c",
        "purple": "#a970ff",
    },
    "matrix": {
        "label": "MATRIX EMERALD",
        "bg_deep": "#040a07",
        "bg_main": "#07110b",
        "bg_rail": "#050d08",
        "bg_panel": "#0b1911",
        "bg_elevated": "#11271a",
        "bg_input": "#08140d",
        "border": "#193b27",
        "border_hi": "#285c3d",
        "text": "#d8f7e4",
        "text_dim": "#6ea885",
        "text_muted": "#3d6b4f",
        "crimson": "#00ff88",
        "crimson_dark": "#0f6e42",
        "crimson_soft": "#6bffba",
        "cyan": "#39e6d0",
        "cyan_bright": "#8effef",
        "cyan_dark": "#0e423b",
        "amber": "#ffd15c",
        "amber_dark": "#524014",
        "green": "#00ff88",
        "purple": "#66d9ff",
    },
    "amber": {
        "label": "AMBER CRT",
        "bg_deep": "#0c0905",
        "bg_main": "#130e08",
        "bg_rail": "#0f0b06",
        "bg_panel": "#1b140b",
        "bg_elevated": "#271d10",
        "bg_input": "#140f08",
        "border": "#3f2e18",
        "border_hi": "#614724",
        "text": "#faebd2",
        "text_dim": "#b3956b",
        "text_muted": "#735d3f",
        "crimson": "#ff9e2c",
        "crimson_dark": "#8a4d0e",
        "crimson_soft": "#ffc069",
        "cyan": "#ffd66b",
        "cyan_bright": "#ffeaab",
        "cyan_dark": "#543e11",
        "amber": "#ff6a3d",
        "amber_dark": "#592212",
        "green": "#a4e85c",
        "purple": "#ff8f5c",
    },
    "cyber": {
        "label": "CYBER VIOLET",
        "bg_deep": "#080611",
        "bg_main": "#0d0a1c",
        "bg_rail": "#0a0715",
        "bg_panel": "#141029",
        "bg_elevated": "#1d183b",
        "bg_input": "#0f0c20",
        "border": "#2d2557",
        "border_hi": "#443880",
        "text": "#e9e4ff",
        "text_dim": "#9087bd",
        "text_muted": "#595282",
        "crimson": "#e04dff",
        "crimson_dark": "#6f1a85",
        "crimson_soft": "#ef8cff",
        "cyan": "#4ff0ff",
        "cyan_bright": "#9bf8ff",
        "cyan_dark": "#114654",
        "amber": "#ffb454",
        "amber_dark": "#523514",
        "green": "#4effa6",
        "purple": "#a970ff",
    },
}

# Active palette dict (mutated in-place when user switches theme so all modules see updated colors!)
COLORS: dict[str, str] = dict(THEMES["darksec"])


def apply_theme_palette(theme_key: str) -> str:
    key = theme_key if theme_key in THEMES else "darksec"
    COLORS.clear()
    COLORS.update(THEMES[key])
    return build_stylesheet(COLORS)


def build_stylesheet(c: dict[str, str]) -> str:
    return f"""
QWidget {{
    background-color: {c['bg_main']};
    color: {c['text']};
    font-family: '{FONT_MONO}', 'DejaVu Sans Mono', monospace;
    font-size: 11px;
}}

QMainWindow {{
    background-color: {c['bg_deep']};
}}

/* Top Command Strip */
QFrame#hudHeader {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {c['bg_deep']}, stop:0.5 {c['bg_panel']}, stop:1 {c['bg_deep']});
    border-bottom: 1px solid {c['crimson_dark']};
}}

/* Left Cyber-Rail Navigation */
QFrame#cyberRail {{
    background-color: {c['bg_rail']};
    border-right: 1px solid {c['border']};
}}

QPushButton[rail="true"] {{
    background-color: transparent;
    color: {c['text_dim']};
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    padding: 7px 2px;
    font-size: 10px;
    font-weight: bold;
    letter-spacing: 0.5px;
    text-align: center;
}}

QPushButton[rail="true"]:hover {{
    background-color: {c['bg_panel']};
    color: {c['text']};
    border-left: 3px solid {c['border_hi']};
}}

QPushButton[rail="true"]:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {c['crimson_dark']}, stop:0.18 {c['bg_elevated']}, stop:1 {c['bg_panel']});
    color: {c['cyan_bright']};
    border-left: 3px solid {c['crimson']};
}}

/* Footer */
QFrame#hudFooter {{
    background-color: {c['bg_deep']};
    border-top: 1px solid {c['border']};
}}

/* Tactical Cards */
QFrame#panelCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {c['bg_panel']}, stop:1 {c['bg_input']});
    border: 1px solid {c['border']};
    border-radius: 7px;
}}

QFrame#panelCardAccent {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {c['bg_panel']}, stop:1 {c['bg_input']});
    border: 1px solid {c['border']};
    border-top: 2px solid {c['crimson']};
    border-radius: 7px;
}}

QFrame#kpiCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {c['bg_elevated']}, stop:1 {c['bg_panel']});
    border: 1px solid {c['border']};
    border-top: 2px solid {c['cyan']};
    border-radius: 6px;
}}

QFrame#kpiCardCrimson {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {c['bg_elevated']}, stop:1 {c['bg_panel']});
    border: 1px solid {c['border']};
    border-top: 2px solid {c['crimson']};
    border-radius: 6px;
}}

QFrame#kpiCardAmber {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {c['bg_elevated']}, stop:1 {c['bg_panel']});
    border: 1px solid {c['border']};
    border-top: 2px solid {c['amber']};
    border-radius: 6px;
}}

/* Brand & Typography */
QLabel#brandTitle {{
    color: {c['crimson']};
    font-family: '{FONT_MONO}', monospace;
    font-size: 16px;
    font-weight: bold;
    letter-spacing: 3px;
    background: transparent;
}}

QLabel#brandVer {{
    color: {c['text_muted']};
    font-size: 9px;
    letter-spacing: 1px;
    background: transparent;
}}

QLabel#sectionTitle {{
    color: {c['cyan']};
    font-size: 10px;
    font-weight: bold;
    letter-spacing: 1.2px;
    background: transparent;
}}

QLabel#dimLabel {{
    color: {c['text_dim']};
    font-size: 10px;
    background: transparent;
}}

QLabel#bigMetric {{
    color: {c['cyan_bright']};
    font-size: 15px;
    font-weight: bold;
    background: transparent;
}}

QLabel#bigMetricCrimson {{
    color: {c['crimson_soft']};
    font-size: 15px;
    font-weight: bold;
    background: transparent;
}}

QLabel#bigMetricAmber {{
    color: {c['amber']};
    font-size: 15px;
    font-weight: bold;
    background: transparent;
}}

/* Status Pills */
QLabel[pill="ok"] {{
    background-color: {c['cyan_dark']};
    color: {c['cyan_bright']};
    border: 1px solid {c['cyan']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: bold;
}}

QLabel[pill="warn"] {{
    background-color: {c['amber_dark']};
    color: {c['amber']};
    border: 1px solid {c['amber']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: bold;
}}

QLabel[pill="err"] {{
    background-color: #2f0d16;
    color: {c['crimson_soft']};
    border: 1px solid {c['crimson']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: bold;
}}

QLabel[pill="info"] {{
    background-color: {c['bg_elevated']};
    color: {c['text']};
    border: 1px solid {c['border_hi']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: bold;
}}

/* Buttons */
QPushButton {{
    background-color: {c['bg_elevated']};
    color: {c['text']};
    border: 1px solid {c['border_hi']};
    border-radius: 5px;
    padding: 4px 9px;
    font-size: 11px;
    font-weight: bold;
}}

QPushButton:hover {{
    border-color: {c['cyan']};
    color: #ffffff;
    background-color: {c['bg_panel']};
}}

QPushButton:pressed {{
    background-color: {c['crimson_dark']};
}}

QPushButton:disabled {{
    color: {c['text_muted']};
    border-color: {c['border']};
    background-color: {c['bg_panel']};
}}

QPushButton#primaryBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {c['crimson_dark']}, stop:1 #6e1527);
    color: #ffffff;
    border: 1px solid {c['crimson']};
}}

QPushButton#primaryBtn:hover {{
    background-color: {c['crimson']};
    color: {c['bg_deep']};
}}

QPushButton#cyanBtn {{
    background-color: {c['cyan_dark']};
    color: {c['cyan_bright']};
    border: 1px solid {c['cyan']};
}}

QPushButton#cyanBtn:hover {{
    background-color: {c['cyan']};
    color: {c['bg_deep']};
}}

QPushButton#callsignBtn {{
    background-color: {c['bg_elevated']};
    color: {c['cyan_bright']};
    border: 1px solid {c['cyan']};
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 10px;
    font-weight: bold;
}}

QPushButton#callsignBtn:hover {{
    background-color: {c['cyan']};
    color: {c['bg_deep']};
}}

QPushButton:checked {{
    background-color: {c['crimson_dark']};
    color: #ffffff;
    border-color: {c['crimson']};
}}

/* Inputs */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background-color: {c['bg_input']};
    color: {c['text']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    padding: 4px 7px;
    selection-background-color: {c['crimson_dark']};
    selection-color: #ffffff;
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border-color: {c['cyan']};
    background-color: {c['bg_deep']};
}}

QComboBox::drop-down {{
    border: none;
    width: 20px;
}}

QComboBox QAbstractItemView {{
    background-color: {c['bg_elevated']};
    color: {c['text']};
    border: 1px solid {c['crimson']};
    selection-background-color: {c['crimson_dark']};
}}

/* Lists & Tables */
QListWidget, QTableWidget {{
    background-color: {c['bg_deep']};
    alternate-background-color: {c['bg_input']};
    color: {c['text']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    gridline-color: {c['bg_elevated']};
    outline: 0;
}}

QListWidget::item {{
    padding: 6px 8px;
    border-bottom: 1px solid {c['bg_panel']};
    border-radius: 3px;
}}

QListWidget::item:hover {{
    background-color: {c['bg_panel']};
}}

QListWidget::item:selected, QTableWidget::item:selected {{
    background-color: {c['crimson_dark']};
    color: #ffffff;
}}

QHeaderView::section {{
    background-color: {c['bg_panel']};
    color: {c['cyan']};
    border: none;
    border-right: 1px solid {c['border']};
    border-bottom: 1px solid {c['crimson_dark']};
    padding: 5px 6px;
    font-weight: bold;
    font-size: 10px;
    letter-spacing: 0.5px;
}}

/* Scrollbars */
QScrollBar:vertical {{
    background: {c['bg_deep']};
    width: 7px;
    border: none;
}}
QScrollBar::handle:vertical {{
    background: {c['border_hi']};
    min-height: 22px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical:hover {{
    background: {c['crimson']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: {c['bg_deep']};
    height: 7px;
    border: none;
}}
QScrollBar::handle:horizontal {{
    background: {c['border_hi']};
    min-width: 22px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {c['crimson']};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QSplitter::handle {{
    background-color: {c['border']};
    width: 2px;
    height: 2px;
}}
QSplitter::handle:hover {{
    background-color: {c['crimson']};
}}

QGroupBox {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {c['bg_panel']}, stop:1 {c['bg_input']});
    border: 1px solid {c['border']};
    border-top: 2px solid {c['border_hi']};
    border-radius: 7px;
    margin-top: 9px;
    padding: 8px 6px 6px 6px;
    font-weight: bold;
    font-size: 10px;
    letter-spacing: 0.8px;
    color: {c['cyan']};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    background-color: {c['bg_main']};
}}

QCheckBox {{
    spacing: 6px;
    background: transparent;
}}

QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid {c['border_hi']};
    border-radius: 3px;
    background: {c['bg_deep']};
}}

QCheckBox::indicator:checked {{
    background: {c['crimson']};
    border-color: {c['crimson_soft']};
}}

QProgressBar {{
    background-color: {c['bg_deep']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    min-height: 18px;
    max-height: 18px;
    text-align: center;
    color: #ffffff;
    font-size: 10px;
    font-weight: bold;
}}

QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {c['crimson_dark']}, stop:0.6 {c['crimson']}, stop:1 {c['cyan_dark']});
    border-radius: 4px;
}}

QDialog {{
    background-color: {c['bg_panel']};
    border: 1px solid {c['crimson']};
}}
"""


STYLESHEET = build_stylesheet(COLORS)
