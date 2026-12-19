"""Theme: dunkles Violett/Gold ("Yu-Gi-Oh").

Fusion-Style als neutrale Basis, darueber eine dunkle Palette (faerbt
auch vom Style gemalte Teile wie Menue-Pfeile/Checkboxen) und ein
durchgaengiges Stylesheet. Eine Stelle fuer die komplette Optik --
Views selbst bleiben stylefrei und importieren abgeleitete Farb-Objekte
(GROUP_HEADER_*, UNTRANSLATED_FG) bzw. die Tokens von hier. Farb-Literale
(#rrggbb) gibt es nur in diesem Modul (test_architecture prueft das).

Das Stylesheet ist eine Vorlage (string.Template): Farben kommen aus den
Tokens, Schriftgroessen aus _FONT_SIZES mal Skalierung (Ansicht ->
Schriftgroesse, set_font_scale).
"""

from __future__ import annotations

from string import Template

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


# Farb-Tokens (eine Quelle der Wahrheit).
_BG          = "#1a1426"   # Fenster-Hintergrund (dunkelviolett)
_PANEL       = "#241a33"   # Panels / Buttons / Header
_BASE        = "#1f1830"   # Eingabefelder / Listen / Tabellen
_HOVER       = "#2c2140"   # Hover-Flaeche, Knopf-Hintergrund
_BORDER      = "#3a2f4d"   # Rahmen
_BORDER_HI   = "#4a3d5e"   # hellerer Rahmen (Buttons), Scrollbalken
_BORDER_LO   = "#332a45"   # Rahmen deaktivierter Knoepfe
_TEXT        = "#efe9f5"   # Haupttext
_TEXT_SOFT   = "#cfc6e0"   # leicht gedaempft (Chips, Beschriftungen)
_HEADER_TEXT = "#cbb6e0"   # Tabellenkoepfe, Abschnittskoepfe
_TEXT_DIM    = "#9b90b5"   # gedaempfter Text, Hinweise
_PLACEHOLDER = "#8e83aa"   # Platzhalter in Eingabefeldern
_DISABLED    = "#6b6280"   # deaktiviert
_FAINT       = "#6d6487"   # sehr blass (leere Spielfeld-Zonen)
_GOLD        = "#d4af37"   # Akzent
_GOLD_HI     = "#e6c34d"   # Akzent hell (Hover)
_GOLD_TEXT   = "#f5e8b8"   # goldener Text auf dunklem Grund (Hover)
_GOLD_DIM    = "#5a4f33"   # Akzent deaktiviert
_GOLD_DIM_FG = "#3a3326"   # Text auf deaktiviertem Akzent
_WARN        = "#e6a23c"   # Warnungen (Regeln, Notation)
_ORANGE      = "#e08a3c"   # unuebersetzte Karten
_OPP_ZONE    = "#231626"   # Spielfeld-Zonen des Gegners
_CARD_FACE   = "#2c2340"   # Platzhalter-Karte (Bild laedt noch)
_CARD_EDGE   = "#6f6786"   # Rand der Platzhalter-Karte

# Abstandsraster (px) fuer Layouts: Views nehmen diese Namen statt Zahlen
# (test_architecture prueft setSpacing/addSpacing/setContentsMargins).
# SPACE_HAIR nur fuer sehr dichte Innenabstaende (Spielfeld-Zonen).
SPACE_HAIR = 2
SPACE_XS = 4
SPACE_S = 8
SPACE_M = 12
SPACE_L = 16

# Schriftgroessen bei Skalierung 1.0 (Wert, Einheit). pt darf eine
# Nachkommastelle haben, px wird auf ganze Pixel gerundet.
_FONT_SIZES = {
    "FS_BASE": (10, "pt"),    # alle Widgets
    "FS_SMALL": (9, "pt"),    # Chips, Filter-Beschriftungen
    "FS_LP": (13, "pt"),      # Lebenspunkte
    "FS_TITLE": (16, "px"),   # Kartentitel
    "FS_PILE": (9, "px"),     # Stapel-Beschriftung im Spielfeld
}

# Auswahl im Menue Ansicht -> Schriftgroesse.
FONT_SCALES = (("Klein", 0.9), ("Normal", 1.0), ("Groß", 1.15), ("Sehr groß", 1.3))


def _build_palette() -> QPalette:
    pal = QPalette()
    C = QColor
    pal.setColor(QPalette.ColorRole.Window, C(_BG))
    pal.setColor(QPalette.ColorRole.WindowText, C(_TEXT))
    pal.setColor(QPalette.ColorRole.Base, C(_BASE))
    pal.setColor(QPalette.ColorRole.AlternateBase, C(_PANEL))
    pal.setColor(QPalette.ColorRole.ToolTipBase, C(_PANEL))
    pal.setColor(QPalette.ColorRole.ToolTipText, C(_TEXT))
    pal.setColor(QPalette.ColorRole.Text, C(_TEXT))
    pal.setColor(QPalette.ColorRole.Button, C(_PANEL))
    pal.setColor(QPalette.ColorRole.ButtonText, C(_TEXT))
    pal.setColor(QPalette.ColorRole.BrightText, C(_GOLD_HI))
    pal.setColor(QPalette.ColorRole.Link, C(_GOLD))
    pal.setColor(QPalette.ColorRole.Highlight, C(_GOLD))
    pal.setColor(QPalette.ColorRole.HighlightedText, C(_BG))
    pal.setColor(QPalette.ColorRole.PlaceholderText, C(_PLACEHOLDER))
    dis = C(_DISABLED)
    for role in (
        QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        pal.setColor(QPalette.ColorGroup.Disabled, role, dis)
    return pal


_QSS_TEMPLATE = Template("""
QWidget { font-size: ${FS_BASE}; }

/* Tabs: gold unterstrichener aktiver Reiter, dezent sonst */
QTabWidget::pane { border-top: 1px solid $BORDER; }
QTabBar::tab {
    background: transparent; color: $TEXT_DIM;
    padding: 7px 16px; border: none; border-bottom: 2px solid transparent;
}
QTabBar::tab:hover { color: $TEXT; }
QTabBar::tab:selected { color: $GOLD; border-bottom: 2px solid $GOLD; }

/* Buttons: violette Pillen, Gold-Akzent bei Hover */
QPushButton {
    background: $HOVER; color: $TEXT;
    border: 1px solid $BORDER_HI; border-radius: 5px; padding: 5px 12px;
}
QPushButton:hover { border-color: $GOLD; color: $GOLD_TEXT; }
QPushButton:pressed { background: $PANEL; }
QPushButton:disabled { color: $DISABLED; border-color: $BORDER_LO; }
QPushButton#primary {
    background: $GOLD; color: $BG; border: none; font-weight: bold;
}
QPushButton#primary:hover { background: $GOLD_HI; }
QPushButton#primary:disabled { background: $GOLD_DIM; color: $GOLD_DIM_FG; }
/* Menue-Knoepfe (Deck-Tab): Pfeil steht im Text, kein zweiter Indikator */
QPushButton#MenuButton::menu-indicator { image: none; width: 0; }
#BarSeparator { background: $BORDER_HI; margin: 4px 0; }
/* „?“ an Kennzahlen: kleiner runder Knopf, springt ins Handbuch */
QToolButton#HelpButton {
    background: transparent; color: $TEXT_DIM; font-weight: bold;
    border: 1px solid $BORDER_HI; border-radius: 9px;
    min-width: 16px; max-width: 16px; min-height: 16px; max-height: 16px;
    padding: 0;
}
QToolButton#HelpButton:hover { color: $GOLD_TEXT; border-color: $GOLD; }

/* Eingaben & Listen */
QLineEdit, QComboBox, QSpinBox, QTextEdit, QTextBrowser,
QListWidget, QTableWidget {
    background: $BASE; border: 1px solid $BORDER; border-radius: 4px;
    selection-background-color: $GOLD; selection-color: $BG;
}
QLineEdit, QComboBox, QSpinBox { padding: 4px 6px; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
QTextEdit:focus, QTextBrowser:focus, QListWidget:focus, QTableWidget:focus {
    border-color: $GOLD;
}
QComboBox QAbstractItemView {
    background: $PANEL; border: 1px solid $BORDER;
    selection-background-color: $GOLD; selection-color: $BG;
}
QListWidget::item, QTableWidget::item { padding: 3px 4px; }
QListWidget::item:hover, QTableWidget::item:hover { background: $HOVER; }
QListWidget::item:selected, QTableWidget::item:selected {
    background: $GOLD; color: $BG;
}

/* Checkbox-Indikatoren (ankreuzbare Listen + QCheckBox) -- ohne dies zeichnet
   Fusion sie dunkel auf dunkel. Angekreuzt = gold gefuellt (Theme-Akzent). */
QCheckBox::indicator, QListWidget::indicator {
    width: 14px; height: 14px;
    border: 1px solid $BORDER_HI; border-radius: 3px; background: $BASE;
}
QCheckBox::indicator:hover, QListWidget::indicator:hover {
    border-color: $GOLD;
}
QCheckBox::indicator:checked, QListWidget::indicator:checked {
    background: $GOLD; border-color: $GOLD;
}

/* Tabellen-Kopf */
QHeaderView::section {
    background: $PANEL; color: $HEADER_TEXT; padding: 4px 6px; border: none;
    border-right: 1px solid $BORDER; border-bottom: 1px solid $BORDER;
}
QTableWidget { gridline-color: $BORDER; }
QTableCornerButton::section { background: $PANEL; border: none; }

/* Gruppenrahmen mit goldenem Titel */
QGroupBox {
    border: 1px solid $BORDER; border-radius: 6px;
    margin-top: 10px; padding-top: 6px; font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 10px; padding: 0 4px; color: $GOLD;
}

/* Abschnittskoepfe ueber Listen/Kaesten (widgets.section_label) */
#SectionLabel { color: $HEADER_TEXT; font-weight: bold; padding-top: 4px; }

/* Menue */
QMenuBar { background: $BG; color: $TEXT; }
QMenuBar::item { padding: 4px 10px; background: transparent; }
QMenuBar::item:selected { background: $HOVER; color: $GOLD; }
QMenu { background: $PANEL; border: 1px solid $BORDER; }
QMenu::item { padding: 5px 22px; }
QMenu::item:selected { background: $GOLD; color: $BG; }
QMenu::item:disabled { color: $DISABLED; }
QMenu::separator { height: 1px; background: $BORDER; margin: 4px 8px; }

/* Statusleiste */
QStatusBar { background: $BG; color: $TEXT_DIM; border-top: 1px solid $BORDER; }
QStatusBar::item { border: none; }
#StatusInfo { color: $TEXT_DIM; padding: 0 6px; }

/* Splitter, Scrollbalken, Fortschritt, Tooltip */
QSplitter::handle { background: $BORDER; }
QSplitter::handle:horizontal { width: 2px; }
QSplitter::handle:vertical { height: 2px; }
QScrollBar:vertical { background: $BG; width: 12px; margin: 0; }
QScrollBar:horizontal { background: $BG; height: 12px; margin: 0; }
QScrollBar::handle:vertical { background: $BORDER_HI; border-radius: 6px; min-height: 24px; }
QScrollBar::handle:horizontal { background: $BORDER_HI; border-radius: 6px; min-width: 24px; }
QScrollBar::handle:hover { background: $GOLD; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QProgressBar {
    border: 1px solid $BORDER; border-radius: 4px;
    text-align: center; background: $BASE; color: $TEXT;
}
QProgressBar::chunk { background: $GOLD; border-radius: 3px; }
QToolTip {
    background: $PANEL; color: $TEXT;
    border: 1px solid $GOLD; padding: 3px;
}
#HoverCardPreview {
    background: $PANEL; color: $TEXT_DIM;
    border: 1px solid $GOLD; padding: 2px;
}
#BoardZone {
    background: $BASE; border: 1px solid $BORDER; border-radius: 4px;
}
#OppBoardZone {
    background: $OPP_ZONE; border: 1px solid $BORDER; border-radius: 4px;
}
#BoardZone[hint="true"] { border: 2px solid $GOLD; }
#TurnLabel { font-weight: bold; color: $GOLD; padding: 0 6px; }
#PhaseButton { padding: 3px 8px; }
#PhaseButton:checked { background: $GOLD; color: $BG; font-weight: bold; }
#LifePoints { font-size: ${FS_LP}; font-weight: bold; color: $GOLD; }
#RuleWarn { color: $WARN; }
#RuleOk { color: $TEXT_DIM; }

/* Benannte Widgets statt Inline-Styles in den Views */
#HintLabel { color: $TEXT_DIM; }
/* Kennzahlen-Kopf der Kombo-Hilfe */
#KpiBar {
    background: $BASE; border: 1px solid $BORDER; border-radius: 4px;
    padding: 4px 8px; color: $TEXT_SOFT;
}
#LintLabel { color: $WARN; }
#CardImage { border: 1px solid $BORDER; color: $TEXT_DIM; }
#CardTitle { font-size: ${FS_TITLE}; font-weight: bold; }
#TokenChip { padding: 1px 6px; }
#HeldCard { border: 2px solid $GOLD; }
QLabel[comboMark="true"] { border: 2px dashed $GOLD; }
#ZonePlaceholder { color: $FAINT; }
#PileCaption { color: $TEXT_SOFT; font-size: ${FS_PILE}; }

/* Suche: Kartenart-Umschalter (Segment) und Filter-Chips */
QPushButton#Segment { border-radius: 0; padding: 4px 6px; }
QPushButton#Segment:checked {
    background: $GOLD; color: $BG; border-color: $GOLD; font-weight: bold;
}
QPushButton#Chip {
    background: $BASE; color: $TEXT_SOFT; border: 1px solid $BORDER;
    border-radius: 10px; padding: 2px 6px; font-size: ${FS_SMALL};
}
QPushButton#Chip:hover { border-color: $GOLD; }
QPushButton#Chip:checked { background: $BORDER_HI; color: $GOLD_TEXT; border-color: $GOLD; }
#FilterCaption { color: $TEXT_DIM; font-size: ${FS_SMALL}; }
""")


def _scaled_size(size: int, unit: str, scale: float) -> str:
    """Schriftgroesse mit Einheit: px ganzzahlig, pt mit hoechstens einer
    Nachkommastelle."""
    if unit == "px":
        return f"{max(1, round(size * scale))}px"
    value = round(size * scale, 1)
    return f"{int(value)}pt" if value == int(value) else f"{value:.1f}pt"


def _build_qss(scale: float = 1.0) -> str:
    """Stylesheet mit allen Tokens; Schriftgroessen mal 'scale'."""
    colors = {name[1:]: value for name, value in globals().items()
              if name.startswith("_") and name[1:].isupper()
              and isinstance(value, str) and value.startswith("#")}
    sizes = {key: _scaled_size(size, unit, scale)
             for key, (size, unit) in _FONT_SIZES.items()}
    return _QSS_TEMPLATE.substitute(colors, **sizes)


def apply_theme(app: QApplication, scale: float = 1.0) -> None:
    """Dunkles Violett/Gold-Theme auf die App legen (Style + Palette + QSS)."""
    app.setStyle("Fusion")
    app.setPalette(_build_palette())
    app.setStyleSheet(_build_qss(scale))


def set_font_scale(app: QApplication, scale: float) -> None:
    """Schriftgroesse zur Laufzeit wechseln -- nur das Stylesheet, Style und
    Palette bleiben (apply_theme erneut wuerde beides zuruecksetzen)."""
    app.setStyleSheet(_build_qss(scale))


# Lesbarkeit: Mindestkontrast (WCAG 2.1) je Text-Token auf den Flaechen, auf
# denen es vorkommt. 4.5 = AA fuer normalen Text; 3.0 fuer bewusst blasse
# Platzhalter ohne eigene Information (leere Spielfeld-Zonen). Deaktivierter
# Text ist nach WCAG ausgenommen. test_gui_units prueft jedes Paar.
CONTRAST_RULES = (
    # (Text-Token, Flaechen, Mindestkontrast)
    ("TEXT", ("BG", "PANEL", "BASE", "HOVER"), 4.5),
    ("TEXT_SOFT", ("BG", "PANEL", "BASE", "HOVER"), 4.5),
    ("HEADER_TEXT", ("BG", "PANEL", "BASE", "HOVER"), 4.5),
    ("TEXT_DIM", ("BG", "PANEL", "BASE", "HOVER"), 4.5),
    ("PLACEHOLDER", ("BASE", "PANEL"), 4.5),
    ("GOLD", ("BG", "PANEL", "BASE", "HOVER"), 4.5),
    ("GOLD_TEXT", ("HOVER",), 4.5),
    ("WARN", ("BG", "PANEL", "BASE"), 4.5),
    ("ORANGE", ("BG", "PANEL", "BASE"), 4.5),
    ("BG", ("GOLD", "GOLD_HI"), 4.5),          # Text auf Gold (Auswahl, Hauptknopf)
    ("FAINT", ("BASE", "OPP_ZONE"), 3.0),
)


def token(name: str) -> str:
    """Farbwert eines Tokens ('TEXT_DIM' -> '#rrggbb')."""
    return globals()["_" + name]


def contrast_ratio(fg: str, bg: str) -> float:
    """Kontrastverhaeltnis zweier #rrggbb-Farben nach WCAG 2.1 (1 … 21)."""
    def lum(color: str) -> float:
        c = color.lstrip("#")
        chans = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
               for v in chans]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    hi, lo = sorted((lum(fg), lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# Abgeleitete Farb-Objekte fuer Views (eine Quelle der Wahrheit: die Tokens
# oben). Kopfzeilen der Sammlungstabelle in Panel/Gold; Karten ohne deutsche
# Uebersetzung warm-orange hervorheben -- abgesetzt vom Gold.
GROUP_HEADER_BG = QColor(_PANEL)
GROUP_HEADER_FG = QColor(_GOLD)
UNTRANSLATED_FG = QColor(_ORANGE)
# Kopf- und Hinweiszeilen in Listen (nicht waehlbar): eigene Farbe statt der
# zu blassen „deaktiviert“-Farbe, die Qt sonst nimmt.
LIST_HEADER_FG = QColor(_HEADER_TEXT)
LIST_NOTE_FG = QColor(_TEXT_DIM)
# Kennzahlen-Kopf der Kombo-Hilfe (Rich Text): Warnungen hervorheben.
KPI_WARN_HTML = _WARN

# Wortlaut-Lesehilfe: Farben je Textteil (Bedingung / Kosten+Ziel /
# Aufloesung / Einschraenkung), als HTML-Farben fuer das QTextBrowser-Markup.
WORDING_COLORS = {
    "condition": _GOLD, "cost": "#7fd18b", "effect": "#8fc7ff",
    "limit": "#c79bff", "plain": _TEXT,
}
