"""Thème sombre épuré (palette Fusion + feuille de style Qt)."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

# Palette de référence (cohérente avec l'icône).
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6c9dff"
ACCENT_PRESSED = "#3d76e0"
BG = "#121419"
PANEL = "#1a1d24"
PANEL_2 = "#212530"
BORDER = "#2c313c"
TEXT = "#e6e8ec"
TEXT_DIM = "#9aa1ad"

STYLESHEET = f"""
* {{
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    color: {TEXT};
}}

QWidget#root {{
    background: {BG};
}}

/* Titre / en-tête */
QLabel#appTitle {{
    font-size: 16px;
    font-weight: 600;
    color: {TEXT};
}}
QLabel#appSubtitle {{
    color: {TEXT_DIM};
    font-size: 12px;
}}
QLabel#brandLabel {{
    color: {TEXT_DIM};
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QLabel#sectionLabel {{
    color: {TEXT_DIM};
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 1px;
}}
QLabel#timeLabel {{
    color: {TEXT_DIM};
    font-variant-numeric: tabular-nums;
    min-width: 96px;
}}

/* Panneaux */
QFrame#panel, QFrame#previewPanel {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}

/* Boutons standards */
QPushButton {{
    background: {PANEL_2};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 14px;
    color: {TEXT};
}}
QPushButton:hover {{ background: #2a2f3a; }}
QPushButton:pressed {{ background: #161922; }}
QPushButton:disabled {{ color: #5b616d; background: #181b22; }}

/* Bouton principal (Convertir) */
QPushButton#primary {{
    background: {ACCENT};
    border: none;
    color: white;
    font-weight: 600;
    padding: 10px 22px;
}}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:pressed {{ background: {ACCENT_PRESSED}; }}
QPushButton#primary:disabled {{ background: #2c3340; color: #6b7280; }}

/* Bouton danger (Annuler) */
QPushButton#danger {{
    background: transparent;
    border: 1px solid #5a3540;
    color: #ff7a90;
}}
QPushButton#danger:hover {{ background: #2a1b20; }}

/* Bouton icône discret (muet) */
QPushButton#iconButton {{
    background: transparent;
    border: none;
    border-radius: 8px;
    font-size: 16px;
    color: {TEXT_DIM};
}}
QPushButton#iconButton:hover {{ background: {PANEL_2}; color: {TEXT}; }}
QPushButton#iconButton:checked {{ color: #ff7a90; }}
QPushButton#iconButton:disabled {{ color: #3a4150; background: transparent; }}

/* Bouton lecture circulaire */
QPushButton#playButton {{
    background: {ACCENT};
    border: none;
    border-radius: 20px;
    color: white;
    font-size: 16px;
}}
QPushButton#playButton:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#playButton:disabled {{ background: #2c3340; color: #6b7280; }}

/* Lien-bouton discret */
QPushButton#link {{
    background: transparent;
    border: none;
    color: {ACCENT};
    padding: 4px 6px;
    text-align: left;
}}
QPushButton#link:hover {{ color: {ACCENT_HOVER}; }}

/* Table de la file d'attente */
QTableWidget {{
    background: {PANEL};
    border: none;
    gridline-color: transparent;
    outline: none;
}}
QTableWidget::item {{
    padding: 8px 10px;
    border-bottom: 1px solid {BORDER};
}}
QTableWidget::item:selected {{
    background: rgba(79, 140, 255, 0.18);
    color: {TEXT};
}}
QHeaderView::section {{
    background: {PANEL};
    color: {TEXT_DIM};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 8px 10px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: {PANEL}; border: none; }}

/* Combos, spin, line edit */
QComboBox, QSpinBox, QLineEdit {{
    background: {PANEL_2};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 18px;
    selection-background-color: {ACCENT};
}}
QComboBox:hover, QSpinBox:hover, QLineEdit:hover {{ border-color: #3a4150; }}
QComboBox:focus, QSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {TEXT_DIM};
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background: {PANEL_2};
    border: 1px solid {BORDER};
    border-radius: 8px;
    selection-background-color: {ACCENT};
    outline: none;
    padding: 4px;
}}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; height: 0; border: none; }}

/* Curseur de lecture / sliders */
QSlider::groove:horizontal {{
    height: 5px;
    background: {BORDER};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: white;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{ background: #e6efff; }}
QSlider:disabled::sub-page:horizontal {{ background: #3a4150; }}
QSlider:disabled::handle:horizontal {{ background: #6b7280; }}

/* Barres de progression */
QProgressBar {{
    background: {PANEL_2};
    border: none;
    border-radius: 6px;
    height: 8px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 6px;
}}
QProgressBar#overall {{
    height: 10px;
}}

/* Bandeau d'info (ffmpeg manquant, etc.) */
QFrame#banner {{
    background: #2a2410;
    border: 1px solid #5a4d1a;
    border-radius: 10px;
}}
QFrame#banner QLabel {{ color: #f1d98c; }}

/* Barre de défilement */
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #353b47; border-radius: 5px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: #424a59; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QToolTip {{
    background: {PANEL_2};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 5px 8px;
    border-radius: 6px;
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(PANEL))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(PANEL_2))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(PANEL_2))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(PANEL_2))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#5b616d")
    )
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET)
