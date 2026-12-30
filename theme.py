from functools import lru_cache

from PySide6.QtCore import Qt, QByteArray
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

CANVAS = "#0e1118"
PANEL = "#171c26"
FIELD = "#111620"
RAISED = "#202735"
BORDER = "#303a4c"
DIVIDER = "#272f3e"
HOVER = "#202a3b"
SELECTED = "#203659"
INK = "#edf2fb"
TEXT = "#c9d4e6"
MUTED = "#a0aec5"
BLUE = "#86b6ff"
PRIMARY = "#3065d9"
AMBER = "#ffca76"
VIOLET = "#c6a5ff"
GREEN = "#65deb6"
ICONS = {
    "layers": "M2 7l10-5 10 5-10 5L2 7zm0 5 10 5 10-5M2 17l10 5 10-5",
    "cube": "M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10M8 4.5l9 5",
    "adapter": "M5 4v9m0 4v3M12 4v3m0 4v9M19 4v8m0 4v4M3 13h4v4H3zM10 7h4v4h-4zM17 12h4v4h-4z",
    "encoder": "M8 6l-6 6 6 6m8-12 6 6-6 6M14 3l-4 18",
    "image": "M3 4h18v16H3zM3 17l5-5 4 4 4-6 5 6M9 9a1 1 0 1 0-2 0 1 1 0 0 0 2 0",
    "export": "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
    "import": "M12 15V3m-5 5 5-5 5 5M4 15v5h16v-5",
    "add": "M5 12h14M12 5v14",
    "scan": "M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5m-1-3h20",
    "search": "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5",
    "edit": "M4 15 16 3l5 5-12 12-6 1zM13 6l5 5",
    "alert": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 8v5m0 3v.1",
    "folder": "M3 5h7l2 3h9v11H3z",
    "reset": "M3 5v6h6M3 11a9 9 0 1 1 2 7",
    "check": "M3 12l6 6L21 6",
    "down": "M6 9l6 6 6-6",
    "up": "M6 15l6-6 6 6",
    "right": "M9 6l6 6-6 6",
    "db": "M3 6a9 3 0 1 1 18 0 9 3 0 1 1-18 0zm0 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0",
    "grid": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "workflow": "M3 3h7v7H3zM14 14h7v7h-7zM6.5 10v4a3.5 3.5 0 0 0 3.5 3.5h4M14 6h6m-3-3v6",
    "clock": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 6v6l4 2",
}


@lru_cache(None)
def icon(name, color=MUTED, size=18, background=""):
    rect = f'<rect width="32" height="32" rx="8" fill="{background}"/>' if background else ""
    transform = 'translate(6 6) scale(.8333)' if background else ""
    view = 32 if background else 24
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {view} {view}">
        {rect}<path d="{ICONS[name]}" transform="{transform}" stroke="{color}" fill="none"
        stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>"""
    pixmap = QPixmap(size * 3, size * 3)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return QIcon(pixmap)


def logo(size=40):
    return icon("layers", "white", size, "#245bd7")


def apply_theme(app):
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in (
        (QPalette.Window, PANEL), (QPalette.WindowText, INK), (QPalette.Base, FIELD),
        (QPalette.AlternateBase, RAISED), (QPalette.Text, INK), (QPalette.PlaceholderText, "#8999b3"),
        (QPalette.Button, RAISED), (QPalette.ButtonText, INK), (QPalette.Highlight, PRIMARY),
        (QPalette.HighlightedText, "#ffffff"), (QPalette.Link, BLUE), (QPalette.LinkVisited, VIOLET),
        (QPalette.ToolTipBase, RAISED), (QPalette.ToolTipText, INK),
        (QPalette.Light, BORDER), (QPalette.Mid, BORDER), (QPalette.Dark, FIELD),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor(MUTED))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)


STYLE = f"""
* {{ font-family: 'Segoe UI'; font-size: 14px; color: {INK}; }}
QMainWindow, QWidget#canvas {{ background: {CANVAS}; }}
QDialog, QFrame#card, QFrame#bar, QScrollArea, QWidget#paper {{ background: {PANEL}; }}
QFrame#bar {{ border-bottom: 1px solid {BORDER}; }}
QFrame#card {{ border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#line {{ background: {BORDER}; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ font-size: 22px; font-weight: 700; }}
QLabel#heading {{ font-size: 18px; font-weight: 700; }}
QLabel#caption {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
QLabel#muted {{ color: {MUTED}; font-size: 13px; }}
QLabel#info {{ background: {RAISED}; color: {TEXT}; border-radius: 7px; padding: 10px; font-size: 13px; }}
QPushButton {{
    border: 1px solid #3a455a; border-radius: 7px; background: {RAISED};
    font-weight: 600; padding: 0 13px; min-height: 36px; color: {INK};
}}
QPushButton:hover {{ background: #29344a; border-color: #637a9d; }}
QPushButton:pressed {{ background: {SELECTED}; }}
QPushButton#primary {{ background: {PRIMARY}; color: white; border-color: #4379e8; }}
QPushButton#primary:hover {{ background: #396fe6; }}
QPushButton#primary:pressed {{ background: #2655b8; }}
QPushButton:disabled, QPushButton#primary:disabled {{ background: #202838; color: #8493aa; border-color: {BORDER}; }}
QPushButton#link {{ border: none; background: transparent; color: {TEXT}; min-height: 26px; padding: 0 3px; font-size: 13px; }}
QPushButton#link:hover {{ color: {BLUE}; }}
QPushButton#tab {{
    padding: 0 8px; min-height: 50px; background: transparent; border: none;
    border-bottom: 3px solid transparent; color: {MUTED}; border-radius: 0;
}}
QPushButton#tab:hover {{ color: {INK}; }}
QPushButton#tab:checked {{ color: {BLUE}; border-color: {BLUE}; }}
QLineEdit, QComboBox, QPlainTextEdit {{
    background: {FIELD}; border: 1px solid #39455a; border-radius: 6px;
    padding: 0 9px; min-height: 34px; selection-background-color: {PRIMARY}; selection-color: white;
}}
QPlainTextEdit {{ padding: 7px 9px; }}
QComboBox {{ padding-right: 5px; }}
QComboBox:editable {{ padding-left: 7px; }}
QComboBox QLineEdit {{ border: none; padding: 0; min-height: 24px; background: transparent; }}
QComboBox::drop-down {{ width: 23px; border: none; }}
QListView, QMenu, QTreeWidget {{
    background: {FIELD}; border: 1px solid {BORDER}; selection-background-color: {SELECTED}; selection-color: {INK};
}}
QMenu::item {{ padding: 7px 18px; }}
QMenu::item:selected {{ background: {SELECTED}; }}
QComboBox[gap="true"] {{ border: 1px solid #aa7938; background: #2e251a; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 1px solid {BLUE}; }}
QTableView, QHeaderView {{ border: none; background: {PANEL}; outline: 0; }}
QTableWidget#workflows::item {{ padding: 0 10px; border-bottom: 1px solid {DIVIDER}; }}
QTableWidget#workflows::item:hover {{ background: {HOVER}; }}
QTableWidget#workflows::item:selected {{ background: {SELECTED}; color: {INK}; }}
QTreeWidget {{ border-radius: 6px; font-size: 13px; outline: 0; }}
QTreeWidget::item {{ height: 28px; padding-left: 4px; }}
QTreeWidget::item:selected {{ background: {SELECTED}; color: {INK}; }}
QHeaderView::section {{ height: 27px; padding: 0 5px; border: none; border-bottom: 1px solid {BORDER};
    background: {RAISED}; color: {TEXT}; font-size: 13px; font-weight: 600; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ width: 10px; background: {PANEL}; }}
QScrollBar:horizontal {{ height: 10px; background: {PANEL}; }}
QScrollBar::handle {{ background: #43516a; border-radius: 4px; margin: 1px; }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover {{ background: #627692; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page, QSplitter::handle {{ background: transparent; }}
QAbstractScrollArea::corner {{ background: {PANEL}; }}
QProgressBar {{ border: none; background: {BORDER}; }}
QProgressBar::chunk {{ background: {BLUE}; }}
QToolTip {{ color: {INK}; background: {RAISED}; padding: 5px; border: 1px solid #445471; }}
"""
