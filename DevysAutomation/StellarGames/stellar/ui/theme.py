"""Colors, fonts, icons and the style sheet."""

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

BG = "#0a0c14"
PANEL = "#11141e"
RAISED = "#191d2a"
HOVER = "#222738"
LINE = "#272d3f"
TEXT = "#e9ecf5"
MUTED = "#929bb2"
GOLD = "#ffc857"
GREEN = "#3ddc84"
RED = "#ff6b6b"
BLUE = "#7cc4ff"

HEAD = "Chakra Petch"
BODY = "Barlow"


def load_fonts():
    for path in (Path(__file__).parent.parent / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(path))


def head_font(size, weight=QFont.Weight.Bold):
    font = QFont(HEAD)
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


# Line icons on a 24 x 24 grid.
ICONS = {
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 16l-5-5-9 9"/>',
    "pixel": '<path d="M12 2v5M12 17v5M2 12h5M17 12h5"/><rect x="9.5" y="9.5" width="5" height="5" fill="{c}"/>',
    "palette": '<path d="M12 3s6 6.4 6 11a6 6 0 0 1-12 0c0-4.600 6-11 6-11z"/><path d="M9.500 14.500a2.800 2.800 0 0 0 2.500 2.800"/>',
    "motion": '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.500 2"/>',
    "loop": '<path d="M4 11a8 8 0 0 1 14-4l2 2M20 4v5h-5M20 13a8 8 0 0 1-14 4l-2-2M4 20v-5h5"/>',
    "count": '<path d="M5 5v14M10 5v14M15 5v14M20 5v14M3 16L22 8"/>',
    "moon": '<path d="M20 14.500A8.500 8.500 0 0 1 9.500 4 8.500 8.500 0 1 0 20 14.500z"/>',
    "variable": '<path d="M8 4C5 4 6.500 11 3.500 12 6.500 13 5 20 8 20M16 4c3 0 1.500 7 4.500 8-3 1-1.500 8-4.500 8M10 10l4 4M14 10l-4 4"/>',
    "mouse": '<rect x="6" y="2.500" width="12" height="19" rx="6"/><path d="M12 6.500v4"/>',
    "key": '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M8 14h8"/>',
    "text": '<path d="M5 6V4h14v2M12 4v16M9 20h6"/>',
    "record": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.500" fill="{c}"/>',
    "down": '<path d="M12 4v12M7 11l5 5 5-5M5 20h14"/>',
    "up": '<path d="M12 16V4M7 9l5-5 5 5M5 20h14"/>',
    "move": '<path d="M5 3l14 8-6 1.800L10 19z"/>',
    "drag": '<circle cx="6" cy="18" r="2.500"/><circle cx="18" cy="6" r="2.500"/><path d="M8 16l8-8" stroke-dasharray="2.500 3"/>',
    "scroll": '<path d="M12 3v18M8 7l4-4 4 4M8 17l4 4 4-4"/>',
    "sound": '<path d="M4 9.500v5h3.500L12 19V5L7.500 9.500zM16 9a4 4 0 0 1 0 6M18.500 6.500a8 8 0 0 1 0 11"/>',
    "switch": '<rect x="2" y="7" width="20" height="10" rx="5"/><circle cx="17" cy="12" r="2.500" fill="{c}"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="1.500" fill="{c}"/>',
    "play": '<path d="M8 5l11 7-11 7z" fill="{c}"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6.500 7l1 13h9l1-13"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',
    "arrow_up": '<path d="M6 14l6-6 6 6"/>',
    "arrow_down": '<path d="M6 10l6 6 6-6"/>',
    "bolt": '<path d="M13 2L5 13.500h6L10 22l9-12h-6.500z"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3.500 6h.01M3.500 12h.01M3.500 18h.01"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M12 2.500v3M12 18.500v3M2.500 12h3M18.500 12h3M5.300 5.300l2.100 2.100M16.600 16.600l2.100 2.100M5.300 18.700l2.100-2.100M16.600 7.400l2.100-2.100"/>',
    "dots": '<path d="M5 12h.01M12 12h.01M19 12h.01" stroke-width="3"/>',
    "window": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18"/>',
    "shrink": '<rect x="3" y="4" width="18" height="16" rx="2"/><rect x="12" y="12" width="7" height="6" rx="1" fill="{c}"/>',
    "expand": '<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/>',
    "target": '<circle cx="12" cy="12" r="7"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5"/>',
    "star": '<path d="M12 1.500l2.300 8.200 8.200 2.300-8.200 2.300L12 22.500l-2.300-8.200L1.500 12l8.200-2.300z" fill="{c}" stroke="none"/>',
}


def pixmap(name, color=TEXT, size=18, scale=2.0):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.800" stroke-linecap="round" stroke-linejoin="round">'
           + ICONS[name].replace("{c}", color) + "</svg>")
    out = QPixmap(round(size * scale), round(size * scale))
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(out.rect()))
    painter.end()
    out.setDevicePixelRatio(scale)
    return out


def icon(name, color=TEXT, size=18, off=None):
    out = QIcon(pixmap(name, color, size))
    if off:
        out = QIcon()
        out.addPixmap(pixmap(name, off, size), QIcon.Mode.Normal, QIcon.State.Off)
        out.addPixmap(pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.On)
    return out


def app_icon():
    out = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#151a2b"))
        p.drawRoundedRect(pm.rect(), size * 0.23, size * 0.23)
        star = pixmap("star", GOLD, size, 1.0)
        inset = size * 0.13
        p.drawPixmap(QRectF(inset, inset, size - 2 * inset, size - 2 * inset), star, QRectF(star.rect()))
        p.end()
        out.addPixmap(pm)
    return out


STYLE = f"""
* {{ font-family: "{BODY}", "Segoe UI"; font-size: 14px; color: {TEXT}; outline: none; }}
QMainWindow, QDialog, #page {{ background: {BG}; }}
QScrollArea, #clear {{ background: transparent; border: none; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-family: "{HEAD}"; font-size: 22px; font-weight: 700; }}
QLabel#h2 {{ font-family: "{HEAD}"; font-size: 15px; font-weight: 600; color: {GOLD}; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#warn {{ color: {GOLD}; }}
QLabel#mono {{ font-family: "Consolas", monospace; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 5px 8px; }}

#nav {{ background: {PANEL}; border-right: 1px solid {LINE}; }}
#nav QToolButton {{ background: transparent; border: none; border-radius: 10px; color: {MUTED};
    font-size: 12px; font-weight: 500; padding: 9px 0 7px 0; }}
#nav QToolButton:hover {{ background: {RAISED}; color: {TEXT}; }}
#nav QToolButton:checked {{ background: {HOVER}; color: {GOLD}; }}

#panel {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 12px; }}
#side {{ background: {BG}; border-right: 1px solid {LINE}; }}
#card {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 11px; }}
#card:hover {{ background: {RAISED}; }}
#card[selected="true"] {{ background: {RAISED}; border-color: {GOLD}; }}
#row {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; }}
#row[open="true"] {{ border-color: #46506e; }}
#toast {{ background: {HOVER}; border: 1px solid #46506e; border-radius: 10px; }}

QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 8px; padding: 7px 14px; font-weight: 500; }}
QPushButton:hover {{ background: {HOVER}; border-color: #3a425a; }}
QPushButton:pressed {{ background: {LINE}; }}
QPushButton:focus, QToolButton:focus {{ border: 1px solid {GOLD}; }}
QPushButton:disabled {{ color: #59617a; }}
QPushButton#gold {{ background: {GOLD}; color: #1a1303; border: 1px solid {GOLD}; font-weight: 600; }}
QPushButton#gold:hover {{ background: #ffd57f; }}
QPushButton#gold:focus {{ border-color: #ffffff; }}
QPushButton#danger {{ color: {RED}; }}
QPushButton#recording {{ background: #4a1d26; border-color: {RED}; color: #ffd9d9; }}
QPushButton#start, QPushButton#stop {{ font-family: "{HEAD}"; font-size: 18px; font-weight: 700; border-radius: 12px; padding: 0 22px; }}
QPushButton#start {{ background: {GREEN}; color: #04210f; border: 2px solid {GREEN}; }}
QPushButton#start:hover {{ background: #63e89d; }}
QPushButton#stop {{ background: {RED}; color: #2a0505; border: 2px solid {RED}; }}
QPushButton#stop:hover {{ background: #ff8a8a; }}
QPushButton#start:focus, QPushButton#stop:focus {{ border-color: #ffffff; }}
QPushButton#seg {{ border-radius: 0; padding: 6px 14px; color: {MUTED}; }}
QPushButton#seg:checked {{ background: {GOLD}; color: #1a1303; border-color: {GOLD}; font-weight: 600; }}
QToolButton#tiny {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 4px; }}
QToolButton#tiny:hover {{ background: {HOVER}; }}
QToolButton#tiny:focus {{ border: 1px solid {GOLD}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: #0d1019; border: 1px solid {LINE}; border-radius: 8px;
    padding: 6px 10px; min-height: 20px; selection-background-color: {GOLD}; selection-color: #1a1303; }}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: #3a425a; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {GOLD}; }}
QLineEdit#title {{ font-family: "{HEAD}"; font-size: 20px; font-weight: 700; background: transparent; border-color: transparent; padding: 4px 8px; }}
QLineEdit#title:hover {{ border-color: {LINE}; }}
QLineEdit#title:focus {{ border-color: {GOLD}; background: #0d1019; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid #3a425a; padding: 4px; selection-background-color: {HOVER}; selection-color: {GOLD}; }}
QMenu {{ background: {RAISED}; border: 1px solid #3a425a; padding: 6px; }}
QMenu::item {{ padding: 8px 22px 8px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {HOVER}; color: {GOLD}; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 6px 4px; }}
QMenu::icon {{ padding-left: 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #46506e; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QListWidget, QPlainTextEdit, QTextEdit {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 12px; padding: 8px; }}
QListWidget::item {{ padding: 9px 8px; border-radius: 7px; }}
QListWidget::item:hover {{ background: {RAISED}; }}
QListWidget::item:selected {{ background: {HOVER}; color: {GOLD}; }}
"""
