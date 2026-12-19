"""Kartenbild-Infrastruktur: Prozess-Cache, Skalierung, Hover-Vorschau.

Eine Quelle fuer die "Bilder nie hotlinken"-Regel: lookup_card_pixmap
liest nur, was cache_image() bereits heruntergeladen hat; fehlende
Bilder laedt der ImageLoader asynchron nach. Dazu das Mixin
CardImageView (grosses Standbild) und programmatisch gezeichnete
Pixmaps fuer das Spielfeld (Kartenruecken, Platzhalter).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, QThreadPool
from PySide6.QtGui import (
    QBrush, QColor, QGuiApplication, QImage, QPainter, QPen, QPixmap,
    QPixmapCache,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

import yugioh_db as ydb

from .tasks import ImageLoader, ImageSignals
from .theme import (
    SPACE_S, _BORDER, _CARD_EDGE, _CARD_FACE, _GOLD, _PANEL, _TEXT_SOFT,
)

# Standard-Bildquelle. Bilder werden lokal zwischengespeichert (kein Hotlinking).
# Bei Bedarf gegen die in der API gelieferte card_images-URL austauschbar.
IMAGE_URL = "https://images.ygoprodeck.com/images/cards/{}.jpg"

_image_pool: QThreadPool | None = None


def image_pool() -> QThreadPool:
    """Eigener Thread-Pool fuer Bild-Downloads: haengende Downloads (bis
    60 s Timeout) blockieren so nie die DbTasks im globalen Pool."""
    global _image_pool
    if _image_pool is None:
        _image_pool = QThreadPool()
        _image_pool.setMaxThreadCount(4)
    return _image_pool


def scale_pixmap(pix: QPixmap, w: int, h: int) -> QPixmap:
    """Pixmap auf w×h einpassen (Seitenverhaeltnis erhalten, glatt)."""
    return pix.scaled(
        w, h,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def lookup_card_pixmap(card_id: int, w: int, h: int, prefix: str):
    """Skaliertes Kartenbild aus dem Prozess-Cache oder der lokalen Datei
    (dann skaliert + gecacht), sonst None -> der Aufrufer laedt asynchron via
    ImageLoader nach. Eine Quelle fuer die „Bilder nie hotlinken"-Regel: es
    wird nur gelesen, was cache_image() bereits heruntergeladen hat. 'prefix'
    trennt die Cache-Eintraege je Darstellungsgroesse ('card'/'detail'/'hover')."""
    key = f"{prefix}:{card_id}"
    cached = QPixmapCache.find(key)
    if cached is not None and not cached.isNull():
        return cached
    path = os.path.join(ydb.IMAGE_DIR, f"{card_id}.jpg")
    if os.path.exists(path):
        pix = QPixmap(path)
        if not pix.isNull():
            pix = scale_pixmap(pix, w, h)
            QPixmapCache.insert(key, pix)
            return pix
    return None


class CardImageView:
    """Mixin fuer Karten-Panels mit grossem Standbild (DetailPanel,
    CardDetailDialog). Erwartet self.image (QLabel) und self.current_id;
    Unterklassen setzen IMG_W/IMG_H und _CACHE_PREFIX. So teilen sich beide
    das Cache-/Disk-/Async-Laden ueber den gemeinsamen Bildcache."""

    IMG_W, IMG_H = 220, 320
    _CACHE_PREFIX = "card"

    def _init_card_image(self) -> None:
        """Im __init__ der Unterklasse aufrufen (richtet die Lade-Signale ein)."""
        self._img_signals = ImageSignals()
        self._img_signals.loaded.connect(self._on_image_loaded)
        self._img_signals.failed.connect(self._on_image_failed)
        self._img_loading: set[int] = set()  # laufende Downloads

    def _load_image(self, card_id: int) -> None:
        pix = lookup_card_pixmap(
            card_id, self.IMG_W, self.IMG_H, self._CACHE_PREFIX
        )
        if pix is not None:
            self.image.setPixmap(pix)
            return
        self.image.setText("Lade …")
        if card_id in self._img_loading:
            return
        self._img_loading.add(card_id)
        image_pool().start(
            ImageLoader(card_id, IMAGE_URL.format(card_id), self._img_signals)
        )

    def _on_image_loaded(self, card_id: int, img: QImage) -> None:
        self._img_loading.discard(card_id)
        pix = scale_pixmap(QPixmap.fromImage(img), self.IMG_W, self.IMG_H)
        QPixmapCache.insert(f"{self._CACHE_PREFIX}:{card_id}", pix)
        if card_id == self.current_id:
            self.image.setPixmap(pix)

    def _on_image_failed(self, card_id: int) -> None:
        self._img_loading.discard(card_id)
        if card_id == self.current_id:
            self.image.setText("(Bild offline nicht verfügbar)")


def pos_over_item_text(view, item, pos) -> bool:
    """True, wenn 'pos' (Viewport-Koord.) horizontal auf dem gerenderten
    Text von 'item' liegt -- nicht im Leerraum rechts davon. Fuer die
    Hover-Resolver von QTableWidget/QListWidget (beide haben
    visualItemRect); die Y-Pruefung erledigt dort schon der Item-Treffer."""
    rect = view.visualItemRect(item)
    pad = 8  # Zell-Padding links + etwas Toleranz am Textende
    text_w = view.fontMetrics().horizontalAdvance(item.text())
    right = min(rect.left() + pad + text_w, rect.right())
    return rect.left() <= pos.x() <= right


def table_card_resolver(table, column: int = 0, role=Qt.ItemDataRole.UserRole):
    """Resolver fuer HoverCardPreview an einer QTableWidget: card_id aus
    'role' der Zelle in 'column', nur wenn der Cursor auf deren Text steht
    (sonst None: andere Spalten, Leerraum)."""
    def resolve(pos):
        row = table.rowAt(pos.y())
        if row < 0 or table.columnAt(pos.x()) != column:
            return None
        item = table.item(row, column)
        if item is None or not pos_over_item_text(table, item, pos):
            return None
        return item.data(role)
    return resolve


def attach_table_preview(table, column: int = 0) -> "HoverCardPreview":
    """Hover-Kartenbild fuer eine Tabelle mit card_id (UserRole) in 'column'
    -- dieselbe Vorschau wie in Sammlung und Deck-Zonen."""
    return HoverCardPreview(table, table_card_resolver(table, column))


class HoverCardPreview(QObject):
    """Schwebende Kartenbild-Vorschau fuer Item-Views (QListWidget/
    QTableWidget). Faehrt die Maus ueber eine Zeile mit zugeordneter Karte,
    erscheint neben dem Cursor ein lazy geladenes Kartenbild -- dieselbe
    Quelle und derselbe Cache wie das grosse Detailbild (card_images/,
    QPixmapCache). Beruehrt die Datenschicht nicht.

    'resolver(pos)' liefert die card_id unter einer Viewport-Position oder
    None (Kopfzeilen/Leerraum -> keine Vorschau). Eine Instanz je View; sie
    haengt sich per Eventfilter an dessen Viewport und raeumt mit der View ab
    (QObject-Parent)."""

    PREVIEW_W, PREVIEW_H = 200, 292

    def __init__(self, view, resolver):
        super().__init__(view)
        self._view = view
        self._resolver = resolver
        self._current = None          # gezeigte/erwartete card_id
        self._last_pos = QPoint()     # letzte globale Cursorposition

        self._popup = QLabel(view)
        self._popup.setObjectName("HoverCardPreview")
        self._popup.setWindowFlags(Qt.WindowType.ToolTip)
        self._popup.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._popup.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._popup.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._popup.hide()

        self._signals = ImageSignals()
        self._signals.loaded.connect(self._on_loaded)
        self._signals.failed.connect(self._on_failed)
        self._loading: set[int] = set()   # laufende Downloads (kein Doppel)

        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        et = event.type()
        if et == QEvent.Type.MouseMove:
            self._last_pos = event.globalPosition().toPoint()
            cid = self._resolver(event.position().toPoint())
            if cid != self._current:
                self._update(cid)
            elif cid is not None and self._popup.isVisible():
                self._place()
        elif et in (
            QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.Wheel,
            QEvent.Type.MouseButtonPress,
        ):
            self._hide()
        return False

    def _update(self, cid) -> None:
        self._current = cid
        if cid is None:
            self._hide()
            return
        pix = lookup_card_pixmap(cid, self.PREVIEW_W, self.PREVIEW_H, "hover")
        if pix is not None:
            self._show_pixmap(pix)
            return
        # Noch nicht lokal -> Platzhalter zeigen, im Hintergrund nachladen.
        self._popup.setPixmap(QPixmap())
        self._popup.setText("Lade …")
        self._popup.setFixedSize(self.PREVIEW_W, self.PREVIEW_H)
        self._place()
        self._popup.show()
        if cid not in self._loading:
            self._loading.add(cid)
            image_pool().start(
                ImageLoader(cid, IMAGE_URL.format(cid), self._signals)
            )

    def _show_pixmap(self, pix: QPixmap) -> None:
        self._popup.setText("")
        self._popup.setPixmap(pix)
        self._popup.setFixedSize(pix.size())
        self._place()
        self._popup.show()

    def _on_loaded(self, card_id: int, img: QImage) -> None:
        self._loading.discard(card_id)
        pix = scale_pixmap(QPixmap.fromImage(img), self.PREVIEW_W, self.PREVIEW_H)
        QPixmapCache.insert(f"hover:{card_id}", pix)
        if card_id == self._current and self._popup.isVisible():
            self._show_pixmap(pix)

    def _on_failed(self, card_id: int) -> None:
        self._loading.discard(card_id)
        if card_id == self._current and self._popup.isVisible():
            self._popup.setText("(Bild offline nicht verfügbar)")

    def _hide(self) -> None:
        self._current = None
        self._popup.hide()

    def _place(self) -> None:
        pt = self._last_pos
        w, h = self._popup.width(), self._popup.height()
        screen = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = pt.x() + 24
        if x + w > geo.right():
            x = pt.x() - w - 24            # nach links kippen, wenn rechts kein Platz
        y = max(geo.top(), min(pt.y() - h // 2, geo.bottom() - h))
        self._popup.move(x, y)


def card_back_pixmap(w: int, h: int) -> QPixmap:
    """Programmatisch gezeichnete Kartenrueckseite (kein Asset), gecacht."""
    key = f"cardback:{w}x{h}"
    pm = QPixmapCache.find(key)
    if pm is not None and not pm.isNull():
        return pm
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(QColor(_BORDER)))
    p.setPen(QPen(QColor(_GOLD), 2))
    p.drawRoundedRect(1, 1, w - 2, h - 2, 6, 6)
    p.setBrush(QBrush(QColor(_PANEL)))
    cx, cy, d = w / 2, h / 2, min(w, h) * 0.26
    p.drawPolygon([QPointF(cx, cy - d), QPointF(cx + d, cy),
                   QPointF(cx, cy + d), QPointF(cx - d, cy)])
    p.end()
    QPixmapCache.insert(key, pm)
    return pm


def placeholder_pixmap(name: str, w: int, h: int) -> QPixmap:
    """Grauer Platzhalter mit Kartennamen, solange das Bild noch laedt/fehlt."""
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(QColor(_CARD_FACE)))
    p.setPen(QPen(QColor(_CARD_EDGE), 1))
    p.drawRoundedRect(0, 0, w - 1, h - 1, 5, 5)
    p.setPen(QColor(_TEXT_SOFT))
    f = p.font(); f.setPointSize(6); p.setFont(f)
    p.drawText(
        pm.rect().adjusted(3, 3, -3, -3),
        int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap),
        (name or "")[:40],
    )
    p.end()
    return pm


class _StripCard(QLabel):
    """Ein Bild der CardStrip; Doppelklick oeffnet die Kartendetails."""

    def __init__(self, card_id: int, parent=None):
        super().__init__(parent)
        self.card_id = card_id
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseDoubleClickEvent(self, event) -> None:
        from . import navigation  # Blatt; lokal, damit images schlank bleibt
        navigation.open_card(self.card_id)


class CardStrip(QWidget):
    """Reihe kleiner Kartenbilder (z. B. die Karten des aktuellen
    Kombo-Schritts). Bilder kommen aus demselben Cache wie ueberall
    (lookup_card_pixmap); fehlende laedt der ImageLoader nach -- bis dahin
    steht der Name im Platzhalter. Doppelklick zeigt die Kartendetails."""

    THUMB_W, THUMB_H = 96, 140
    _CACHE_PREFIX = "strip"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(SPACE_S)
        self._row.addStretch()
        self.setFixedHeight(self.THUMB_H)
        self._labels: dict[int, _StripCard] = {}
        self._loading: set[int] = set()
        self._signals = ImageSignals()
        self._signals.loaded.connect(self._on_loaded)
        self._signals.failed.connect(self._loading.discard)

    def card_ids(self) -> list[int]:
        return list(self._labels)

    def set_cards(self, cards: list[tuple[int, str]]) -> None:
        """Karten (card_id, Name) in dieser Reihenfolge zeigen."""
        for label in self._labels.values():
            self._row.removeWidget(label)
            label.deleteLater()
        self._labels = {}
        for card_id, name in cards:
            if card_id in self._labels:
                continue
            label = _StripCard(card_id, self)
            label.setFixedSize(self.THUMB_W, self.THUMB_H)
            label.setToolTip(f"{name}\n(Doppelklick: Details)")
            pix = lookup_card_pixmap(card_id, self.THUMB_W, self.THUMB_H,
                                     self._CACHE_PREFIX)
            if pix is not None:
                label.setPixmap(pix)
            else:
                label.setObjectName("CardImage")  # Rahmen + gedaempfter Text
                label.setWordWrap(True)
                label.setText(name)
                self._fetch(card_id)
            self._row.insertWidget(self._row.count() - 1, label)
            self._labels[card_id] = label

    def _fetch(self, card_id: int) -> None:
        if card_id in self._loading:
            return
        self._loading.add(card_id)
        image_pool().start(
            ImageLoader(card_id, IMAGE_URL.format(card_id), self._signals))

    def _on_loaded(self, card_id: int, img: QImage) -> None:
        self._loading.discard(card_id)
        pix = scale_pixmap(QPixmap.fromImage(img), self.THUMB_W, self.THUMB_H)
        QPixmapCache.insert(f"{self._CACHE_PREFIX}:{card_id}", pix)
        label = self._labels.get(card_id)
        if label is not None:
            label.setText("")
            label.setPixmap(pix)
