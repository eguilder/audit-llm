from functools import lru_cache

from PySide6.QtCore import Qt, QByteArray
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

BLUE = "#245bd7"
MUTED = "#64748b"
INK = "#19273d"
AMBER = "#ab5d09"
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
    "right": "M9 6l6 6-6 6",
    "db": "M3 6a9 3 0 1 1 18 0 9 3 0 1 1-18 0zm0 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0",
    "grid": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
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
    return icon("layers", "white", size, BLUE)


STYLE = """
* { font-family: 'Segoe UI'; font-size: 14px; color: #19273d; }
QMainWindow, QWidget#canvas { background: #f4f6fa; }
QDialog, QFrame#card, QFrame#bar, QScrollArea, QWidget#paper { background: white; }
QFrame#bar { border-bottom: 1px solid #dce2ec; }
QFrame#card { border: 1px solid #dce2ec; border-radius: 12px; }
QFrame#line { background: #e5e9f1; }
QLabel { background: transparent; }
QLabel#brand { font-size: 22px; font-weight: 700; }
QLabel#heading { font-size: 18px; font-weight: 700; }
QLabel#caption { color: #43536a; font-size: 13px; font-weight: 600; }
QLabel#muted { color: #64748b; font-size: 13px; }
QLabel#info { background: #f4f7fb; color: #475971; border-radius: 6px; padding: 10px; font-size: 13px; }
QPushButton {
    border: 1px solid #d6deea; border-radius: 7px; background: white;
    font-weight: 600; padding: 0 13px; min-height: 36px; color: #34455e;
}
QPushButton:hover { background: #f2f6ff; border-color: #a6b9df; }
QPushButton:pressed { background: #e1ebff; }
QPushButton#primary { background: #245bd7; color: white; border-color: #245bd7; }
QPushButton#primary:hover { background: #164bc5; }
QPushButton#primary:pressed { background: #123b99; }
QPushButton:disabled, QPushButton#primary:disabled { background: #edf1f7; color: #8795a9; border-color: #e5eaf1; }
QPushButton#link { border: none; background: transparent; color: #50627c; min-height: 26px; padding: 0 3px; font-size: 13px; }
QPushButton#link:hover { color: #245bd7; }
QPushButton#tab {
    padding: 0 8px; min-height: 50px; background: transparent; border: none;
    border-bottom: 3px solid transparent; color: #5b6b82; border-radius: 0;
}
QPushButton#tab:hover { color: #245bd7; }
QPushButton#tab:checked { color: #245bd7; border-color: #245bd7; }
QLineEdit, QComboBox, QPlainTextEdit {
    background: white; border: 1px solid #d4ddea; border-radius: 6px;
    padding: 0 9px; min-height: 34px; selection-background-color: #245bd7;
}
QPlainTextEdit { padding: 7px 9px; }
QComboBox { padding-right: 5px; }
QComboBox:editable { padding-left: 7px; }
QComboBox QLineEdit { border: none; padding: 0; min-height: 24px; }
QComboBox::drop-down { width: 23px; border: none; }
QComboBox QAbstractItemView, QMenu, QListWidget { background: white; border: 1px solid #dce2ec; selection-background-color: #e8efff; selection-color: #245bd7; }
QMenu::item { padding: 7px 18px; }
QMenu::item:selected { background: #edf3ff; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid #3974ed; }
QComboBox[gap="true"] { border: 1px solid #e7b66a; background: #fffbf3; }
QComboBox[gap="true"] QLineEdit { background: transparent; }
QTableView, QHeaderView { border: none; background: white; outline: 0; }
QHeaderView::section { padding: 0 10px; border: none; border-top: 1px solid #e5eaf2;
    border-bottom: 1px solid #e5eaf2; background: #f7f9fc; color: #54657f; font-size: 13px; font-weight: 600; }
QHeaderView::section:first { padding-left: 20px; }
QScrollArea { border: none; }
QScrollBar:vertical { width: 10px; background: transparent; }
QScrollBar::handle:vertical { background: #ccd5e2; border-radius: 4px; min-height: 32px; margin: 1px; }
QScrollBar::handle:vertical:hover { background: #acbace; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QSplitter::handle { background: transparent; }
QToolTip { color: #19273d; background: white; padding: 5px; border: 1px solid #dce2ec; }
"""
