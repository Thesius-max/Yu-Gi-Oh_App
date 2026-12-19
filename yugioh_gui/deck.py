"""Deck-Tab: drei Zonen-Panels plus Kombo-Hilfe (sechs Reiter).

ZonePanel (Main/Extra/Side mit Bestands-Warnung '⚠ fehlt n') und
DeckView: Deck-Auswahl mit den Menues "Deck" (Umbenennen, Kopieren,
.ydk-Import/-Export, Loeschen) und "Werkzeuge" (Korpus, Vergleich,
Einkaufsliste, Deck-Statistik, Small World, Aufdecken-/Verbannen-
Rechner), EINE Knopfleiste unter den Zonen fuer die gewaehlte Karte
(aktive Zone = zuletzt angewaehlte), dazu die Kombo-Hilfe mit Kombos/
Fahrplan/Vorschlaegen/Starthand/Hebel/Notizen (Deck-Notizen mit
Auto-Speichern + Side-Plaene). Wirkt nach aussen nur ueber Callbacks
(open_combo/open_card).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QMimeData, QTimer, Qt
from PySide6.QtGui import QAction, QDrag, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame,
    QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QSplitter, QStackedWidget, QTabWidget, QVBoxLayout, QWidget
)

import yugioh_db as ydb

from . import navigation
from .carddetail import CardDetailDialog, CardSearchDialog
from .theme import KPI_WARN_HTML, SPACE_XS
from .widgets import (
    EmptyHintList, action_button, header_item, menu_button, note_item,
    primary, section_label, with_help,
)
from .deck_dialogs import (
    ComboFromDeckDialog, DeckCorpusDiffDialog, DeckStatsDialog,
    DrawCalcDialog, ReferenceDeckDialog, ShoppingListDialog, SidePlanDialog,
    SmallWorldDialog, StarthandStatsDialog,
)
from .exporting import (
    read_pdf_text, read_text_file, resolve_export_path, write_csv_file,
    write_text_file, write_text_pdf,
)
from .images import HoverCardPreview, pos_over_item_text
from .labels import (
    CATEGORY_DE, CATEGORY_ORDER, ROLE_DE, SIM_COPIES_DATA, ZONE_LABELS,
    import_report_lines, often, pct
)

# Handbuch-Abschnitte zu den Kennzahlen (Ziel der „?“-Knoepfe).
_HELP_CONSISTENCY = "Zahlen verstehen#Starter, Handtrap, Brick"
_HELP_LINES = "Zahlen verstehen#Startbarkeit einer Linie"
_HELP_SIM = "Zahlen verstehen#Starthand-Simulator"
_HELP_LEVER = "Zahlen verstehen#Hebel: eine Kopie mehr oder weniger"
from .repository import CardRepository


# ---------------------------------------------------------------------------
# Deckbuilding (eigener Tab)
# ---------------------------------------------------------------------------



# Hinweis in leeren Zonen (statt eines leeren Kastens).
_ZONE_HINTS = {
    "main": "Noch keine Karten — „+ Karte hinzufügen“ sucht und legt sie ab.",
    "extra": "Noch keine Karten — Fusion, Synchro, Xyz und Link landen "
             "automatisch hier.",
    "side": "Leer — Karten fürs Side Deck mit „+ Side…“ oder „→ Side“ "
            "aus Main/Extra.",
}
_NO_DECK_HINT = "Kein Deck gewählt — oben „Neues Deck“ oder ein Deck auswählen."


def _looks_like_ydk(text: str) -> bool:
    """Datei ohne bekannte Endung: .ydk erkennt man an '#main'/'!side'."""
    return any(ln.strip().lower() in ("#main", "#extra", "!side")
               for ln in text.splitlines())


# Ziehen & Ablegen zwischen den Zonen: MIME-Typ mit "zone:card_id".
DECK_CARD_MIME = "application/x-ygo-deck-card"


def drop_target_ok(natural: str, from_zone: str, to_zone: str) -> bool:
    """Darf eine Karte mit natuerlicher Zone 'natural' von 'from_zone' nach
    'to_zone' gezogen werden? Main/Extra <-> Side, nie Main <-> Extra (die
    Kartenart bestimmt die Zone, wie bei deck_zone_for)."""
    if from_zone == to_zone:
        return False
    if to_zone == "side":
        return True
    return from_zone == "side" and to_zone == natural


class ZoneList(EmptyHintList):
    """Kartenliste einer Zone mit Ziehen & Ablegen: eine Karte in eine
    andere Zone ziehen verschiebt eine Kopie (mit Umschalt alle Kopien).
    Die Pruefung der Zielzone macht DeckView.can_drop, das Verschieben
    DeckView.drop_card (Datenschicht, wie „→ Side“)."""

    def __init__(self, zone: str, owner: "DeckView", hint: str):
        super().__init__(hint)
        self.zone = zone
        self.owner = owner
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def drag_payload(self) -> QMimeData | None:
        item = self.currentItem()
        cid = item.data(Qt.ItemDataRole.UserRole) if item else None
        if cid is None:
            return None
        mime = QMimeData()
        mime.setData(DECK_CARD_MIME, f"{self.zone}:{cid}".encode())
        return mime

    def startDrag(self, _actions) -> None:
        mime = self.drag_payload()
        if mime is None:
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)

    @staticmethod
    def parse(mime) -> tuple[str, int] | None:
        if mime is None or not mime.hasFormat(DECK_CARD_MIME):
            return None
        try:
            zone, cid = bytes(mime.data(DECK_CARD_MIME)).decode().split(":")
            return zone, int(cid)
        except ValueError:
            return None

    def _accepts(self, event) -> bool:
        payload = self.parse(event.mimeData())
        return payload is not None and self.owner.can_drop(
            payload[1], payload[0], self.zone)

    def dragEnterEvent(self, event) -> None:
        if self._accepts(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        payload = self.parse(event.mimeData())
        if payload is None or not self._accepts(event):
            event.ignore()
            return
        all_copies = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        self.owner.drop_card(payload[1], payload[0], self.zone, all_copies)


class ZonePanel(QGroupBox):
    """Eine Deck-Zone: Liste der Karten. Die Knoepfe fuer die gewaehlte
    Karte liegen einmal unter allen Zonen (DeckView)."""

    def __init__(self, zone: str, owner: "DeckView"):
        super().__init__(ZONE_LABELS[zone])
        self.zone = zone
        self.owner = owner
        self._shortages: dict[int, int] = {}
        self._wishes: dict[int, int] = {}
        self._bans: dict[int, str] = {}

        v = QVBoxLayout(self)
        self.list = ZoneList(zone, owner, _ZONE_HINTS[zone])
        self.list.customContextMenuRequested.connect(self._on_context_menu)
        v.addWidget(self.list)
        # Schwebende Kartenbild-Vorschau beim Ueberfahren einer Karte.
        self._hover = HoverCardPreview(self.list, self._hover_card_id)
        # Doppelklick auf eine Karte -> read-only Detail-Pop-up (geteilt ueber
        # die DeckView, analog zum Sammlung-Tab).
        self.list.itemDoubleClicked.connect(self._on_double_click)
        # Auswahl meldet die aktive Zone an die gemeinsame Knopfleiste.
        self.list.currentItemChanged.connect(
            lambda cur, _prev: owner._on_zone_current(self.zone, cur))
        # Entf entfernt die gewaehlte Karte (nur mit Fokus auf der Liste).
        delete = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.list)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(lambda: owner.remove(self.zone))
        self.delete_shortcut = delete

    def selected_card_id(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def context_menu_at(self, pos) -> QMenu | None:
        """Rechtsklick an 'pos' (Viewport): Karte waehlen und das Menue mit
        den Aktionen der Knopfleiste bauen; None auf Kopfzeilen/Leerraum."""
        item = self.list.itemAt(pos)
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:
            return None
        self.list.setCurrentItem(item)
        return self.owner.card_context_menu(self.list)

    def _on_context_menu(self, pos) -> None:
        menu = self.context_menu_at(pos)
        if menu is not None:
            menu.exec(self.list.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def _hover_card_id(self, pos):
        """card_id, wenn 'pos' (Viewport-Koord.) auf dem Namenstext einer
        Karte liegt; None bei Gruppen-Kopfzeilen und Leerraum (auch rechts
        vom Text) -- speist die Hover-Bildvorschau."""
        item = self.list.itemAt(pos)
        if item is None or not pos_over_item_text(self.list, item, pos):
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _on_double_click(self, item) -> None:
        """Detail-Pop-up der Karte oeffnen; Gruppen-Kopfzeilen (ohne card_id)
        ignorieren."""
        card_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        if card_id is not None:
            self.owner.open_card_detail(card_id)

    def populate(self, rows, shortages: dict[int, int] | None = None,
                 wishes: dict[int, int] | None = None,
                 bans: dict[int, str] | None = None) -> int:
        # Auswahl ueber den Neuaufbau retten -- sonst muss man die Karte nach
        # jedem +1/-1 neu anklicken.
        keep = self.selected_card_id()
        # Neuaufbau ohne Auswahl-Signale: die aktive Zone bleibt, wie sie war.
        self.list.blockSignals(True)
        self.list.clear()
        self._shortages = shortages or {}
        self._wishes = wishes or {}
        self._bans = bans or {}
        total = sum(r["quantity"] for r in rows)
        # Nur das Main-Deck nach Monster/Zauber/Falle gruppieren; Extra ist
        # ohnehin reines Extra-Monster, Side bleibt eine einfache Liste.
        if self.zone == "main":
            buckets: dict[str, list] = {c: [] for c in CATEGORY_ORDER}
            for r in rows:
                buckets[ydb.card_category(r["type"])].append(r)
            for cat in CATEGORY_ORDER:
                group = buckets[cat]
                if not group:
                    continue
                self._add_group_header(
                    CATEGORY_DE[cat], sum(r["quantity"] for r in group)
                )
                for r in group:
                    self._add_card_item(r)
        else:
            for r in rows:
                self._add_card_item(r)
        if keep is not None:
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                    self.list.setCurrentRow(i)
                    break
        self.list.blockSignals(False)
        return total

    def _add_card_item(self, r) -> None:
        text = f"{r['quantity']}x  {r['name']}"
        ban = self._bans.get(r["card_id"])
        if ban:
            text += f"  {ydb.BAN_MARK[ban]}"
        if self._wishes.get(r["card_id"]):
            text += "  ★"
        # Fehlbestand gilt je Karte ueber alle Zonen dieses Decks zusammen.
        missing = self._shortages.get(r["card_id"], 0)
        if missing:
            text += f"   ⚠ fehlt {missing}"
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, r["card_id"])
        tips = []
        if ban:
            tips.append(f"TCG-Banliste: {ydb.ban_label(ban)}")
        if missing:
            tips.append(
                f"Bestand deckt dieses Deck nicht: {missing} Kopie(n) fehlen "
                "(Kopien in anderen Decks zählen als gebunden).")
        if tips:
            item.setToolTip("\n".join(tips))
        self.list.addItem(item)

    def _add_group_header(self, label: str, count: int) -> None:
        # nicht auswählbar (kein card_id)
        self.list.addItem(header_item(f"— {label} ({count}) —"))



class DeckView(QWidget):
    def __init__(self, repo: CardRepository):
        super().__init__()
        self.repo = repo
        self.deck_id: int | None = None
        self._consistency_stats: dict | None = None   # fuer den Kennzahlen-Kopf
        # Wird von MainWindow gesetzt: oeffnet eine Kombo im Kombos-Tab.
        self.open_combo_callback = None
        # Wird von MainWindow gesetzt: callback(card_id) -- Karte im
        # DetailPanel des Suche-Tabs zeigen (fuer Vorschlaege).
        self.open_card_callback = None
        # Read-only Detail-Pop-up (Doppelklick in einer Zone), lazy angelegt
        # und ueber alle drei Zonen wiederverwendet.
        self._detail_dialog: CardDetailDialog | None = None

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.deck_cb = QComboBox()
        self.deck_cb.currentIndexChanged.connect(self._on_deck_selected)
        new_btn = QPushButton("Neues Deck")
        new_btn.clicked.connect(self._new_deck)
        # Seltener Gebrauchtes in zwei Menue-Knoepfen statt sieben Knoepfen.
        self.deck_menu_btn = menu_button("Deck ▾", (
            ("Umbenennen…", self._rename_deck, ""),
            ("Kopieren…", self._copy_deck,
             "Kopie mit allen Karten, Notizen und Side-Plänen anlegen "
             "(z. B. zum Ausprobieren einer Variante)"),
            None,
            ("Importieren…", self._import_deck,
             "Deck aus .ydk, Text, Markdown oder PDF anlegen"),
            ("Exportieren…", self._export_deck,
             "Als .ydk, Text, PDF, Markdown oder CSV speichern"),
            ("Kombo-Linien exportieren…", self._export_combos,
             "Die Kombo-Linien des Decks als .txt oder .pdf weitergeben"),
            None,
            ("Deck löschen…", self._delete_deck, ""),
        ))
        self.tools_menu_btn = menu_button("Werkzeuge ▾", (
            ("Korpus…", self._open_corpus,
             "Referenz-Decks (Meta-Listen) als Datenbasis für "
             "Kartenvorschläge verwalten"),
            ("Vergleich…", self._open_corpus_diff,
             "Aktuelles Deck mit einer Korpus-/Meta-Liste vergleichen "
             "(was fehlt dir, was hast du extra)"),
            ("Einkaufsliste…", self._open_shopping_list,
             "Fehlende Karten über alle eigenen Decks zusammen (mit Export, "
             "gekaufte Karten in die Sammlung buchen)"),
            ("Fehlende Karten auf die Wunschliste", self._wish_shortages,
             "Karten, die der Bestand für dieses Deck nicht deckt, auf die "
             "Wunschliste setzen (★)"),
            None,
            ("Deck-Statistik…", self._open_deck_stats,
             "Kartenarten, Stufen, Eigenschaften, Typen und Archetypen als "
             "Balken, dazu Ø ATK"),
            ("Small-World-Brücken…", self._open_small_world,
             "Welche Monster verbinden Handkarte und Ziel für Small World?"),
            ("Aufdecken- & Verbannen-Rechner…", self._open_draw_calc,
             "Chance auf Treffer beim Aufdecken (Prosperity) und darauf, dass "
             "Zielkarten beim verdeckten Verbannen (Desires) übrig bleiben"),
        ))
        top.addWidget(QLabel("Deck:"))
        top.addWidget(self.deck_cb, stretch=1)
        top.addWidget(new_btn)
        top.addWidget(self.deck_menu_btn)
        top.addWidget(self.tools_menu_btn)
        layout.addLayout(top)

        zones_widget = QWidget()
        zones_v = QVBoxLayout(zones_widget)
        zones_v.setContentsMargins(0, 0, 0, 0)
        zones = QHBoxLayout()
        self._zones_layout = zones
        # Zone, deren Karte gerade gewaehlt ist (Ziel der Knopfleiste).
        self._active_zone: str | None = None
        self.panels = {
            "main": ZonePanel("main", self),
            "extra": ZonePanel("extra", self),
            "side": ZonePanel("side", self),
        }
        zones.addWidget(self.panels["main"], stretch=3)
        zones.addWidget(self.panels["extra"], stretch=2)
        zones.addWidget(self.panels["side"], stretch=2)
        zones_v.addLayout(zones, stretch=1)

        # Eine Knopfleiste fuer alle Zonen: Hinzufuegen links, Aktionen fuer
        # die gewaehlte Karte rechts (wirken auf die aktive Zone).
        bar = QHBoxLayout()
        add_btn = QPushButton("+ Karte hinzufügen")
        add_btn.setToolTip("Karte suchen und ins Deck legen — Main oder Extra "
                           "Deck ergibt sich aus der Kartenart. Mit Strg+Klick "
                           "ins Side Deck.")
        add_btn.clicked.connect(self._add_clicked)
        self.add_btn = primary(add_btn)
        side_btn = QPushButton("+ Side…")
        side_btn.setToolTip("Karte suchen und ins Side Deck legen")
        side_btn.clicked.connect(lambda: self.add_card_dialog("side"))
        bar.addWidget(add_btn)
        bar.addWidget(side_btn)
        sep = QFrame()
        sep.setObjectName("BarSeparator")
        sep.setFixedWidth(1)
        bar.addSpacing(SPACE_XS)
        bar.addWidget(sep)
        bar.addSpacing(SPACE_XS)
        # Eine Aktionsquelle fuer Knopfleiste UND Rechtsklick-Menue der
        # Zonen: die Knoepfe spiegeln diese QActions (action_button).
        self.card_actions: dict[str, QAction] = {}
        for key, text, tip in (
            ("minus", "\u22121", "Eine Kopie weniger"),
            ("plus", "+1", "Eine Kopie mehr (höchstens 3 je Karte)"),
            ("remove", "Entfernen", "Karte aus dieser Zone entfernen (Entf)"),
            ("move", "\u2192 Side", "Eine Kopie ins Side Deck verschieben"),
        ):
            act = QAction(text, self)
            act.setToolTip(tip)
            act.triggered.connect(lambda _=False, k=key: self._on_card_action(k))
            self.card_actions[key] = act
        self.minus_btn = action_button(self.card_actions["minus"])
        self.plus_btn = action_button(self.card_actions["plus"])
        self.remove_btn = action_button(self.card_actions["remove"])
        self.move_btn = action_button(self.card_actions["move"])
        for b in (self.minus_btn, self.plus_btn, self.remove_btn, self.move_btn):
            bar.addWidget(b)
        bar.addStretch()
        zones_v.addLayout(bar)
        self._update_card_buttons()

        combo_box = QGroupBox("Kombo-Hilfe")
        cv = QVBoxLayout(combo_box)
        # Kennzahlen-Kopf: immer sichtbar, egal welcher Reiter offen ist.
        self.kpi = QLabel("")
        self.kpi.setObjectName("KpiBar")
        self.kpi.setWordWrap(True)
        self.kpi.setTextFormat(Qt.TextFormat.RichText)
        cv.addLayout(with_help(self.kpi, _HELP_CONSISTENCY))
        # Drei Reiter statt sechs: „Spielen“ und „Verbessern“ mit
        # Unterseiten-Umschalter, dazu Notizen (show_helper waehlt per Name).
        self.helper_tabs = QTabWidget()
        cv.addWidget(self.helper_tabs)
        self._helper_pages: dict[str, tuple[int, QPushButton | None, QStackedWidget | None, QWidget]] = {}

        kombos_tab = QWidget()
        kv = QVBoxLayout(kombos_tab)
        kv.addWidget(section_label("Kombos nach Abdeckung"))
        self.combo_list = EmptyHintList()
        self.combo_list.currentItemChanged.connect(self._on_combo_selected)
        kv.addWidget(self.combo_list, stretch=1)
        kv.addWidget(section_label("Bausteine", "vorhanden / benötigt"))
        self.combo_pieces = EmptyHintList("Wähle oben eine Kombo — hier "
                                          "stehen ihre Bausteine.")
        kv.addWidget(self.combo_pieces, stretch=1)
        kv.addWidget(section_label("Schritte"))
        self.combo_steps = EmptyHintList("Die Schritte der gewählten Kombo "
                                         "erscheinen hier.")
        self.combo_steps.setWordWrap(True)
        kv.addWidget(self.combo_steps, stretch=1)
        self.add_missing_btn = QPushButton("Fehlende Bausteine ins Deck")
        self.add_missing_btn.clicked.connect(self._add_missing)
        kv.addWidget(self.add_missing_btn)
        self.new_combo_btn = QPushButton("Neue Kombo aus diesem Deck…")
        self.new_combo_btn.clicked.connect(self._new_combo_from_deck)
        kv.addWidget(self.new_combo_btn)

        plan_tab = QWidget()
        pv = QVBoxLayout(plan_tab)
        self.consistency = QLabel("")
        self.consistency.setWordWrap(True)
        pv.addLayout(with_help(self.consistency, _HELP_CONSISTENCY))
        pv.addWidget(section_label("Rollen im Deck", "Main + Extra"))
        self.role_summary = QListWidget()
        pv.addWidget(self.role_summary, stretch=1)
        pv.addLayout(with_help(
            section_label("Linien zum Boss", "Doppelklick öffnet die Kombo"),
            _HELP_LINES))
        self.boss_lines = QListWidget()
        self.boss_lines.itemDoubleClicked.connect(self._open_line)
        pv.addWidget(self.boss_lines, stretch=1)

        sug_tab = QWidget()
        sv = QVBoxLayout(sug_tab)
        self.gap_label = QLabel("")
        self.gap_label.setWordWrap(True)
        sv.addWidget(self.gap_label)
        sv.addWidget(section_label("Karten aus den Kombos, die im Deck fehlen",
                                   "Doppelklick zeigt die Karte"))
        self.suggestion_list = QListWidget()
        self.suggestion_list.itemDoubleClicked.connect(self._open_suggestion)
        sv.addWidget(self.suggestion_list, stretch=1)
        take_btn = QPushButton("Ins Deck übernehmen")
        take_btn.setToolTip("Gewählten Vorschlag ins Deck legen "
                            "(Extra-Deck-Monster landen im Extra Deck)")
        take_btn.clicked.connect(self._take_suggestion)
        sv.addWidget(take_btn)

        sim_tab = QWidget()
        siv = QVBoxLayout(sim_tab)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Rechenart:"))
        self.sim_mode_cb = QComboBox()
        self.sim_mode_cb.addItem("alle zusammen", True)
        self.sim_mode_cb.addItem("mindestens eine", False)
        self.sim_mode_cb.currentIndexChanged.connect(self._recompute_prob)
        mode_row.addWidget(self.sim_mode_cb)
        mode_row.addStretch()
        siv.addLayout(mode_row)
        siv.addWidget(section_label("Wahrscheinlichkeit in der Starthand",
                                    "Karten ankreuzen"))
        self.sim_cards = QListWidget()
        self.sim_cards.itemChanged.connect(self._recompute_prob)
        siv.addWidget(self.sim_cards, stretch=1)
        self.sim_fill_btn = QPushButton("Aus gewählter Kombo füllen")
        self.sim_fill_btn.clicked.connect(self._fill_from_combo)
        siv.addWidget(self.sim_fill_btn)
        self.sim_prob = QLabel("")
        self.sim_prob.setWordWrap(True)
        siv.addLayout(with_help(self.sim_prob, _HELP_SIM))
        draw_row = QHBoxLayout()
        self.sim_draw_btn = QPushButton("Hand ziehen")
        self.sim_draw_btn.clicked.connect(self._draw_hand)
        draw_row.addWidget(self.sim_draw_btn)
        draw_row.addWidget(QLabel("Größe:"))
        self.sim_hand_cb = QComboBox()
        self.sim_hand_cb.addItem("5 (First)", 5)
        self.sim_hand_cb.addItem("6 (Second)", 6)
        draw_row.addWidget(self.sim_hand_cb)
        draw_row.addStretch()
        self.sim_stats_btn = QPushButton("Statistik…")
        self.sim_stats_btn.setToolTip(
            "10 000 Hände ziehen: wie oft ist mindestens eine Kombo-Linie "
            "startbar, wie oft zwei, wie oft mit Handtrap?")
        self.sim_stats_btn.clicked.connect(self._open_stats)
        draw_row.addWidget(self.sim_stats_btn)
        siv.addLayout(draw_row)
        self.sim_hand = QListWidget()
        siv.addWidget(self.sim_hand, stretch=1)
        self.sim_verdict = QLabel("")
        self.sim_verdict.setWordWrap(True)
        siv.addWidget(self.sim_verdict)

        lever_tab = QWidget()
        lv = QVBoxLayout(lever_tab)
        self.lever_base = QLabel("")
        self.lever_base.setWordWrap(True)
        lv.addLayout(with_help(self.lever_base, _HELP_LEVER))
        self.lever_list = QListWidget()
        self.lever_list.currentItemChanged.connect(self._show_lever_detail)
        lv.addWidget(self.lever_list, stretch=1)
        self.lever_detail = QLabel("")
        self.lever_detail.setWordWrap(True)
        lv.addWidget(self.lever_detail)

        notes_tab = QWidget()
        nv = QVBoxLayout(notes_tab)
        nv.addWidget(section_label("Notizen", "speichert automatisch"))
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(
            "Matchups, Ideen, was beim Testen auffiel …")
        self.notes_edit.setMinimumHeight(48)
        self.notes_edit.textChanged.connect(self._on_notes_edited)
        nv.addWidget(self.notes_edit, stretch=1)
        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(600)
        self._notes_timer.timeout.connect(self.flush_pending)
        self._notes_deck_id: int | None = None   # Deck, zu dem der Text gehoert
        self._notes_dirty = False
        nv.addWidget(section_label("Side-Pläne", "je Matchup rein/raus"))
        self.plan_list = EmptyHintList(
            "Noch keine Side-Pläne — „Neu…“ legt fest, welche Side-Karten "
            "gegen ein Deck rein- und welche Karten rausgehen.")
        self.plan_list.setMinimumHeight(48)
        self.plan_list.itemDoubleClicked.connect(lambda _it: self._edit_side_plan())
        self.plan_list.currentItemChanged.connect(
            lambda *_: self._update_plan_buttons())
        nv.addWidget(self.plan_list, stretch=1)
        plan_row = QHBoxLayout()
        self.plan_new_btn = QPushButton("Neu…")
        self.plan_new_btn.clicked.connect(self._new_side_plan)
        self.plan_edit_btn = QPushButton("Bearbeiten…")
        self.plan_edit_btn.clicked.connect(self._edit_side_plan)
        self.plan_del_btn = QPushButton("Löschen")
        self.plan_del_btn.clicked.connect(self._delete_side_plan)
        for b in (self.plan_new_btn, self.plan_edit_btn, self.plan_del_btn):
            plan_row.addWidget(b)
        plan_row.addStretch()
        nv.addLayout(plan_row)
        self._add_helper_group("Spielen", (("Kombos", kombos_tab),
                                           ("Fahrplan", plan_tab),
                                           ("Starthand", sim_tab)))
        self._add_helper_group("Verbessern", (("Hebel", lever_tab),
                                              ("Vorschläge", sug_tab)))
        self._add_helper_group("Notizen", (("Notizen", notes_tab),))

        main_split = QSplitter(Qt.Orientation.Horizontal)
        main_split.addWidget(zones_widget)
        main_split.addWidget(combo_box)
        main_split.setSizes([680, 400])
        layout.addWidget(main_split, stretch=1)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self._reload_decks()

    # -- Deck-Auswahl / Verwaltung ------------------------------------------

    def _reload_decks(self) -> None:
        self.flush_pending()
        self.deck_cb.blockSignals(True)
        self.deck_cb.clear()
        decks = ydb.list_decks(self.repo.db_path) if self.repo.exists() else []
        for d in decks:
            self.deck_cb.addItem(d["name"], d["deck_id"])
        self.deck_cb.blockSignals(False)
        self.deck_id = decks[0]["deck_id"] if decks else None
        if decks:
            self.deck_cb.setCurrentIndex(0)
        self.refresh()

    def reload_decks(self) -> None:
        """Deckliste neu laden (z. B. nach dem Wiederherstellen einer
        Sicherung); waehlt das erste Deck."""
        self._reload_decks()

    def _on_deck_selected(self, _index: int) -> None:
        self.flush_pending()
        self.deck_id = self.deck_cb.currentData()
        self.refresh()

    def select_deck(self, deck_id: int) -> None:
        """Deck per ID auswaehlen, falls vorhanden (Sitzungswiederherstellung)."""
        idx = self.deck_cb.findData(deck_id)
        if idx >= 0:
            self.deck_cb.setCurrentIndex(idx)

    def _new_deck(self) -> None:
        if not self.repo.exists():
            return
        name, ok = QInputDialog.getText(self, "Neues Deck", "Name des Decks:")
        if ok and name.strip():
            deck_id = ydb.create_deck(self.repo.db_path, name.strip())
            self._reload_decks()
            idx = self.deck_cb.findData(deck_id)
            if idx >= 0:
                self.deck_cb.setCurrentIndex(idx)

    def _rename_deck(self) -> None:
        if self.deck_id is None:
            return
        name, ok = QInputDialog.getText(
            self, "Deck umbenennen", "Neuer Name:", QLineEdit.EchoMode.Normal,
            self.deck_cb.currentText())
        if ok and name.strip():
            deck_id = self.deck_id
            ydb.rename_deck(self.repo.db_path, deck_id, name.strip())
            self._reload_decks()
            self.select_deck(deck_id)

    def _copy_deck(self) -> None:
        if self.deck_id is None:
            return
        name, ok = QInputDialog.getText(
            self, "Deck kopieren", "Name der Kopie:", QLineEdit.EchoMode.Normal,
            f"{self.deck_cb.currentText()} (Kopie)")
        if ok and name.strip():
            self.flush_pending()
            new_id = ydb.duplicate_deck(self.repo.db_path, self.deck_id, name.strip())
            self._reload_decks()
            self.select_deck(new_id)
            navigation.show_status(f"Deck kopiert: {name.strip()}")

    def _open_corpus(self) -> None:
        """Referenz-Decks (Korpus) verwalten -- eigener Dialog, damit sie
        die normale Deck-Auswahl nie verstopfen."""
        if not self.repo.exists():
            return
        ReferenceDeckDialog(self.repo, self).exec()
        self.refresh()  # Korpus speist Vorschlaege und Vergleich

    def _open_shopping_list(self) -> None:
        """Einkaufsliste, vorgewaehlt auf das aktuelle Deck (in der Liste auf
        „alle + Wunschliste“ umschaltbar)."""
        if not self.repo.exists():
            return
        dlg = ShoppingListDialog(self.repo, self, deck_id=self.deck_id)
        dlg.exec()
        dlg.deleteLater()
        if dlg.bought:
            self.refresh()               # Bestand geaendert -> ⚠ fehlt n neu

    def _wish_shortages(self) -> None:
        """Fehlende Karten dieses Decks auf die Wunschliste (Ziel = Bestand
        + Fehlmenge; bestehende Wuensche werden nur angehoben)."""
        if not self.repo.exists() or self.deck_id is None:
            return
        changed = ydb.wish_deck_shortages(self.repo.db_path, self.deck_id)
        if changed:
            navigation.show_status(
                f"{len(changed)} Karte(n) auf die Wunschliste gesetzt "
                f"({sum(c['quantity'] for c in changed)} Kopien Ziel-Bestand).")
            self.refresh()
        else:
            navigation.show_status(
                "Nichts zu tun — der Bestand deckt dieses Deck, oder die "
                "Karten stehen schon auf der Wunschliste.")

    def _open_corpus_diff(self) -> None:
        """Aktuelles Deck mit einem anderen eigenen Deck oder einer
        Korpus-/Referenz-Liste vergleichen."""
        if not self.repo.exists() or self.deck_id is None:
            QMessageBox.information(self, "Vergleich", "Kein Deck ausgewählt.")
            return
        others = [d for d in ydb.list_decks(self.repo.db_path)
                  if d["deck_id"] != self.deck_id]
        if not others and not ydb.list_reference_decks(self.repo.db_path):
            QMessageBox.information(
                self, "Vergleich",
                "Kein zweites Deck zum Vergleichen. Lege eines an (z. B. über "
                "„Deck ▾ → Kopieren…“) oder importiere Referenz-Listen über "
                "„Korpus…“.",
            )
            return
        DeckCorpusDiffDialog(self.repo, self.deck_id, self).exec()

    def _open_deck_stats(self) -> None:
        """Zusammensetzung des aktuellen Decks als Balken."""
        if not self.repo.exists() or self.deck_id is None:
            navigation.show_status("Kein Deck ausgewählt.")
            return
        dlg = DeckStatsDialog(self.repo, self.deck_id, self)
        dlg.exec()
        dlg.deleteLater()

    def _open_small_world(self) -> None:
        """Small-World-Bruecken; ohne Deck ueber alle Karten."""
        if not self.repo.exists():
            return
        dlg = SmallWorldDialog(self.repo, self.deck_id, self)
        dlg.exec()
        dlg.deleteLater()

    def _open_draw_calc(self) -> None:
        """Aufdecken-/Verbannen-Rechner, mit dem aktuellen Deck vorbelegt."""
        if not self.repo.exists():
            return
        dlg = DrawCalcDialog(self.repo, self.deck_id, self)
        dlg.exec()
        dlg.deleteLater()

    def _delete_deck(self) -> None:
        if self.deck_id is None:
            return
        reply = QMessageBox.question(
            self, "Deck löschen",
            f"Deck '{self.deck_cb.currentText()}' löschen?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            ydb.delete_deck(self.repo.db_path, self.deck_id)
            self._reload_decks()

    # -- Import / Export (.ydk) ----------------------------------------------

    def _import_deck(self) -> None:
        """Deck aus .ydk (Passcodes) oder aus einer Deckliste anlegen:
        .txt/.md bzw. Text eines PDFs -- die eigenen Deck-Exporte ebenso wie
        schlichte Listen ("3x Name", Abschnitte Main/Extra/Side)."""
        if not self.repo.exists():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Deck importieren", "",
            "Decklisten (*.ydk *.txt *.md *.pdf);;YGOPro-Deck (*.ydk);;"
            "Text/Markdown (*.txt *.md);;PDF-Datei (*.pdf);;Alle Dateien (*)",
        )
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        try:
            text = read_pdf_text(path) if ext == ".pdf" else read_text_file(path)
        except OSError as exc:
            QMessageBox.warning(self, "Import fehlgeschlagen", str(exc))
            return
        if ext == ".pdf" and not text.strip():
            QMessageBox.warning(
                self, "Import fehlgeschlagen",
                "Das PDF enthält keinen lesbaren Text (z. B. ein Scan). "
                "Importieren lassen sich PDFs mit Textebene, etwa der "
                "eigene PDF-Export eines Decks.",
            )
            return
        as_ydk = ext == ".ydk" or (ext not in (".txt", ".md", ".pdf")
                                   and _looks_like_ydk(text))
        default = (None if as_ydk else ydb.deck_list_title(text)) or \
            os.path.splitext(os.path.basename(path))[0]
        name, ok = QInputDialog.getText(
            self, "Deck importieren", "Name des Decks:", text=default
        )
        if not ok or not name.strip():
            return
        db = self.repo.db_path
        if as_ydk:
            deck_id, report = ydb.import_deck_ydk(db, name.strip(), text)
        else:
            deck_id, report = ydb.import_deck_list(db, name.strip(), text)
        if deck_id is None:
            hint = ("Eventuell hilft ein Daten-Update (python -m yugioh_db build)."
                    if as_ydk else
                    "Erwartet werden Zeilen wie „3x Kartenname“ (deutsch oder "
                    "englisch), optional mit Abschnitten Main/Extra/Side.")
            QMessageBox.warning(
                self, "Import fehlgeschlagen",
                "Keine der Karten wurde in der Datenbank gefunden. " + hint,
            )
            return
        lines = import_report_lines(report)
        self._reload_decks()
        idx = self.deck_cb.findData(deck_id)
        if idx >= 0:
            self.deck_cb.setCurrentIndex(idx)
        if len(lines) > 1:
            QMessageBox.information(self, "Deck importiert", "\n\n".join(lines))
        else:
            self.status.setText(lines[0] + "  " + self.status.text())

    def _export_deck(self) -> None:
        """Deck als .ydk (Passcodes) oder vollstaendig -- mit Effekttexten,
        Rollen und Rulings -- als .txt/.pdf, Markdown (.md) oder CSV fuer
        Excel (.csv) exportieren."""
        if self.deck_id is None:
            return
        suggested = self.deck_cb.currentText().strip() or "deck"
        path, selected = QFileDialog.getSaveFileName(
            self, "Deck exportieren", suggested + ".ydk",
            "YGOPro-Deck (*.ydk);;Textdatei (*.txt);;PDF-Datei (*.pdf);;"
            "Markdown (*.md);;CSV für Excel (*.csv)",
        )
        if not path:
            return
        path, ext = resolve_export_path(
            path, selected,
            {"YGOPro": ".ydk", "Text": ".txt", "PDF": ".pdf", "Markdown": ".md",
             "CSV": ".csv"},
            default_ext=".ydk",
        )
        db, did = self.repo.db_path, self.deck_id
        try:
            if ext == ".ydk":
                write_text_file(path, ydb.export_deck_ydk(db, did))
            elif ext == ".md":
                write_text_file(path, ydb.export_deck_markdown(db, did))
            elif ext == ".csv":
                write_csv_file(path, ydb.export_deck_csv(db, did))
            elif ext == ".pdf":
                write_text_pdf(path, ydb.export_deck_text(db, did))
            else:
                write_text_file(path, ydb.export_deck_text(db, did))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export fehlgeschlagen", str(exc))
            return
        self.status.setText(f"Deck exportiert nach {path}")
        navigation.show_status(f"Deck exportiert nach {path}")

    # -- Anzeige ------------------------------------------------------------

    def open_card_detail(self, card_id: int) -> None:
        """Read-only Detail-Pop-up einer Karte (Doppelklick in einer Zone);
        eine je DeckView wiederverwendete Instanz, refresht nach DE-Bearbeitung
        die Zonenlisten."""
        if self._detail_dialog is None:
            self._detail_dialog = CardDetailDialog(self.repo, self)
            self._detail_dialog.translation_changed.connect(self.refresh)
        self._detail_dialog.load(card_id)
        self._detail_dialog.show()
        self._detail_dialog.raise_()
        self._detail_dialog.activateWindow()

    def refresh(self) -> None:
        if self.deck_id is None:
            for p in self.panels.values():
                p.list.clear()
            self._active_zone = None
            self._update_card_buttons()
            self._fit_side_zone(0)
            self.status.setText(
                "Kein Deck ausgewählt. Lege über 'Neues Deck' eines an."
            )
            self._refresh_consistency()
            self._refresh_kpis()
            self._refresh_plan()
            self._refresh_combos()
            self._refresh_suggestions()
            self._refresh_simulator()
            self._refresh_leverage()
            self._refresh_notes()
            return
        # Sammlung<->Deck-Abgleich: fehlende Kopien je Karte (andere Decks
        # binden Bestand). Nur Warnung, blockiert nichts.
        availability = ydb.deck_availability(self.repo.db_path, self.deck_id)
        shortages = {
            a["card_id"]: a["missing"] for a in availability if a["missing"]
        }
        wishes = ydb.wishlist_card_ids(self.repo.db_path)
        bans = ydb.banlist_status(self.repo.db_path)
        for zone, panel in self.panels.items():
            rows = ydb.deck_cards(self.repo.db_path, self.deck_id, zone)
            total = panel.populate(rows, shortages, wishes, bans)
            panel.setTitle(f"{ZONE_LABELS[zone]}  ({total})")
            if zone == "side":
                self._fit_side_zone(total)
        if (self._active_zone is not None
                and self.panels[self._active_zone].selected_card_id() is None):
            self._active_zone = None          # Karte ist weg (entfernt/verschoben)
        self._update_card_buttons()
        checks = ydb.validate_deck(self.repo.db_path, self.deck_id)
        if shortages:
            copies = sum(shortages.values())
            checks.append(
                (False, f"Bestand: {copies} Kopie(n) fehlen "
                        f"({len(shortages)} Karten)")
            )
        else:
            checks.append((True, "Bestand gedeckt"))
        parts = [("\u2713 " if ok else "\u2717 ") + txt for ok, txt in checks]
        self.status.setText("     ".join(parts))
        self._refresh_consistency()
        self._refresh_kpis(shortages)
        self._refresh_plan()
        self._refresh_combos()
        self._refresh_suggestions()
        self._refresh_simulator()
        self._refresh_leverage()
        self._refresh_notes()

    # -- Notizen & Side-Plaene ------------------------------------------------

    def _on_notes_edited(self) -> None:
        if self._notes_deck_id is None:
            return
        self._notes_dirty = True
        self._notes_timer.start()

    def flush_pending(self) -> None:
        """Ungespeicherte Deck-Notizen sofort schreiben (Deckwechsel,
        Refresh, Fenster schliessen) -- immer ins Deck, zu dem sie gehoeren."""
        self._notes_timer.stop()
        if not self._notes_dirty or self._notes_deck_id is None:
            return
        self._notes_dirty = False
        if self.repo.exists():
            ydb.set_deck_notes(self.repo.db_path, self._notes_deck_id,
                               self.notes_edit.toPlainText())

    def _refresh_notes(self) -> None:
        self.flush_pending()
        has_deck = self.deck_id is not None and self.repo.exists()
        text = ydb.deck_notes(self.repo.db_path, self.deck_id) if has_deck else ""
        self._notes_deck_id = None               # Laden ist keine Eingabe
        if self.notes_edit.toPlainText() != text:
            self.notes_edit.setPlainText(text)    # sonst Cursor behalten
        self._notes_deck_id = self.deck_id if has_deck else None
        self.notes_edit.setEnabled(has_deck)
        self.plan_new_btn.setEnabled(has_deck)
        self._refresh_side_plans()

    def _refresh_side_plans(self, select: int | None = None) -> None:
        keep = select if select is not None else self._selected_plan_id()
        self.plan_list.clear()
        if self.deck_id is None or not self.repo.exists():
            self._update_plan_buttons()
            return
        for plan in ydb.list_side_plans(self.repo.db_path, self.deck_id):
            notes = ydb.side_plan_check(self.repo.db_path, plan["plan_id"])
            mark = "⚠ " if notes else ""
            item = QListWidgetItem(
                f"{mark}{plan['name']}  ·  +{plan['n_in']} / −{plan['n_out']}")
            item.setData(Qt.ItemDataRole.UserRole, plan["plan_id"])
            item.setData(Qt.ItemDataRole.UserRole + 1, plan["name"])
            tip = "\n".join(notes) if notes else "Stimmig (rein = raus)."
            if plan["notes"]:
                tip = plan["notes"] + "\n\n" + tip
            item.setToolTip(tip)
            self.plan_list.addItem(item)
            if plan["plan_id"] == keep:
                self.plan_list.setCurrentItem(item)
        self._update_plan_buttons()

    def _selected_plan_id(self) -> int | None:
        item = self.plan_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _update_plan_buttons(self) -> None:
        on = self._selected_plan_id() is not None
        self.plan_edit_btn.setEnabled(on)
        self.plan_del_btn.setEnabled(on)

    def _new_side_plan(self) -> None:
        self._open_side_plan(None)

    def _edit_side_plan(self) -> None:
        plan_id = self._selected_plan_id()
        if plan_id is not None:
            self._open_side_plan(plan_id)

    def _open_side_plan(self, plan_id: int | None) -> None:
        if self.deck_id is None or not self.repo.exists():
            return
        dlg = SidePlanDialog(self.repo, self.deck_id, plan_id, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_side_plans(select=dlg.plan_id)
        dlg.deleteLater()

    def _delete_side_plan(self) -> None:
        plan_id = self._selected_plan_id()
        if plan_id is None:
            return
        name = self.plan_list.currentItem().data(Qt.ItemDataRole.UserRole + 1)
        reply = QMessageBox.question(
            self, "Side-Plan löschen", f"Side-Plan „{name}“ löschen?")
        if reply == QMessageBox.StandardButton.Yes:
            ydb.delete_side_plan(self.repo.db_path, plan_id)
            self._refresh_side_plans()

    def _open_stats(self) -> None:
        if self.deck_id is None or not self.repo.exists():
            return
        dlg = StarthandStatsDialog(
            self.repo, self.deck_id, self.sim_hand_cb.currentData(), self)
        dlg.exec()
        dlg.deleteLater()

    def _export_combos(self) -> None:
        """Kombo-Linien des Decks als .txt oder .pdf speichern."""
        if self.deck_id is None:
            return
        suggested = (self.deck_cb.currentText().strip() or "deck") + "-kombos"
        path, selected = QFileDialog.getSaveFileName(
            self, "Kombo-Linien exportieren", suggested + ".txt",
            "Textdatei (*.txt);;PDF-Datei (*.pdf)",
        )
        if not path:
            return
        path, ext = resolve_export_path(
            path, selected, {"PDF": ".pdf", "Text": ".txt"}, default_ext=".txt"
        )
        try:
            text = ydb.export_deck_combos_text(self.repo.db_path, self.deck_id)
            if ext == ".pdf":
                write_text_pdf(path, text)
            else:
                write_text_file(path, text)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export fehlgeschlagen", str(exc))
            return
        self.status.setText(f"Kombo-Linien exportiert nach {path}")
        navigation.show_status(f"Kombo-Linien exportiert nach {path}")

    # -- Kombo-Hilfe --------------------------------------------------------

    # -- Reiter-Gruppen der Kombo-Hilfe ---------------------------------------

    def _add_helper_group(self, title: str, pages) -> None:
        """Reiter 'title' mit Unterseiten; ab zwei Seiten ein Umschalter
        (Segment-Knoepfe) ueber einem QStackedWidget."""
        tab_index = self.helper_tabs.count()
        if len(pages) == 1:
            name, page = pages[0]
            self.helper_tabs.addTab(page, title)
            self._helper_pages[name] = (tab_index, None, None, page)
            return
        host = QWidget()
        v = QVBoxLayout(host)
        v.setContentsMargins(0, SPACE_XS, 0, 0)
        row = QHBoxLayout()
        row.setSpacing(0)
        stack = QStackedWidget()
        group = QButtonGroup(host)
        for i, (name, page) in enumerate(pages):
            btn = QPushButton(name)
            btn.setObjectName("Segment")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            group.addButton(btn, i)
            row.addWidget(btn)
            stack.addWidget(page)
            self._helper_pages[name] = (tab_index, btn, stack, page)
        group.idClicked.connect(stack.setCurrentIndex)
        row.addStretch()
        v.addLayout(row)
        v.addWidget(stack, stretch=1)
        self.helper_tabs.addTab(host, title)

    def helper_page_names(self) -> list[str]:
        return list(self._helper_pages)

    def show_helper(self, name: str) -> None:
        """Unterseite 'name' („Kombos“, „Hebel“ …) samt Reiter zeigen."""
        tab_index, btn, stack, page = self._helper_pages[name]
        self.helper_tabs.setCurrentIndex(tab_index)
        if stack is not None:
            btn.setChecked(True)
            stack.setCurrentWidget(page)

    def current_helper(self) -> str:
        """Name der gerade sichtbaren Unterseite."""
        tab = self.helper_tabs.currentIndex()
        for name, (tab_index, _btn, stack, page) in self._helper_pages.items():
            if tab_index == tab and (stack is None or stack.currentWidget() is page):
                return name
        return ""

    # -- Kennzahlen-Kopf ----------------------------------------------------

    def _refresh_kpis(self, shortages: dict[int, int] | None = None) -> None:
        """Kopf der Kombo-Hilfe: Kartenzahl, ≥1 Starter (5/6 Karten),
        Banliste, fehlender Bestand -- Warnungen hervorgehoben."""
        if self.deck_id is None or not self.repo.exists():
            self.kpi.setText("Kein Deck gewählt.")
            self.kpi.setToolTip("")
            return

        def warn(text: str) -> str:
            return f'<span style="color:{KPI_WARN_HTML}">⚠ {text}</span>'

        db = self.repo.db_path
        parts, tips = [], []
        main = ydb.deck_counts(db, self.deck_id)["main"]
        size = f"<b>{main}</b> Karten"
        parts.append(size if 40 <= main <= 60 else warn(f"{main} Karten"))
        tips.append("Main Deck: 40–60 Karten.")
        stats = self._consistency_stats
        if stats and stats["roles"].get("starter"):
            p5 = stats["hands"][5]["starter"]
            p6 = stats["hands"][6]["starter"]
            parts.append(f"Starter <b>{pct(p5)}</b> / <b>{pct(p6)}</b>")
            for hand, p in ((5, p5), (6, p6)):
                tips.append(f"{often(p, f'Starthänden mit {hand} Karten')} "
                            "hast du mindestens einen Starter.")
        else:
            parts.append("Starter –")
            tips.append("Noch keine Starter: Rollen der Kombo-Bausteine im "
                        "Kombos-Tab vergeben.")
        if ydb.banlist_date(db) is not None:
            issues = ydb.deck_banlist_issues(db, self.deck_id)
            parts.append(warn(f"Banliste {len(issues)}") if issues
                         else "Banliste ✓")
            tips.append("TCG-Banliste: beratend, nichts wird blockiert.")
        missing = sum((shortages or {}).values())
        parts.append(warn(f"fehlt {missing}") if missing else "Bestand ✓")
        tips.append("Bestand: Kopien, die deine Sammlung für dieses Deck "
                    "nicht deckt (andere Decks binden mit).")
        self.kpi.setText("  ·  ".join(parts))
        self.kpi.setToolTip("\n".join(tips))

    def _refresh_consistency(self) -> None:
        """Zieh-Wahrscheinlichkeiten der Starthand (aus den Kombo-Rollen)."""
        self.consistency.setToolTip("")
        self._consistency_stats = None
        if self.deck_id is None or not self.repo.exists():
            self.consistency.setText("")
            return
        stats = ydb.deck_consistency(self.repo.db_path, self.deck_id)
        self._consistency_stats = stats
        if stats["deck_size"] == 0:
            self.consistency.setText("")
            return
        roles = stats["roles"]
        if not roles.get("starter"):
            self.consistency.setText(
                "Konsistenz: keine Starter im Main Deck — Rollen der "
                "Kombo-Bausteine im Tab 'Kombos' vergeben."
            )
            return
        lines = [
            "Kopien im Main: " + "  ·  ".join(
                f"{ROLE_DE[r]} {roles[r]}" for r in ydb.COMBO_ROLES if roles.get(r)
            )
        ]
        tips = []
        for hand, p in stats["hands"].items():
            line = f"Starthand {hand}: ≥1 Starter {pct(p['starter'])}"
            hands = f"Starthänden mit {hand} Karten"
            tips.append(f"{often(p['starter'], hands)} hast du mindestens "
                        "einen Starter.")
            if roles.get("handtrap"):
                line += f"  ·  ≥1 Handtrap {pct(p['handtrap'])}"
                tips.append(f"{often(p['handtrap'], hands)} hast du mindestens "
                            "eine Handtrap.")
            line += f"  ·  Brick {pct(p['brick'])}"
            tips.append(f"{often(p['brick'], hands)} fehlt jeder Starter (Brick).")
            lines.append(line)
        self.consistency.setText("\n".join(lines))
        self.consistency.setToolTip("\n".join(tips))

    @staticmethod
    def _add_plan_header(lst: QListWidget, text: str) -> None:
        lst.addItem(header_item(f"— {text} —"))

    @staticmethod
    def _add_plan_note(lst: QListWidget, text: str) -> None:
        lst.addItem(note_item(text))

    def _refresh_plan(self) -> None:
        """Fahrplan: Rollen-Bestand des Decks und Linien je Bossmonster."""
        self.role_summary.clear()
        self.boss_lines.clear()
        if self.deck_id is None or not self.repo.exists():
            return
        summary = ydb.deck_role_summary(self.repo.db_path, self.deck_id)
        if not summary:
            self._add_plan_note(
                self.role_summary,
                "Keine Rollen im Deck — Bausteine im Tab 'Kombos' einstufen.",
            )
        for role in ydb.COMBO_ROLES:
            cards = summary.get(role)
            if not cards:
                continue
            total = sum(c["copies"] for c in cards)
            self._add_plan_header(self.role_summary, f"{ROLE_DE[role]} ({total})")
            for c in cards:
                self.role_summary.addItem(f"{c['copies']}x  {c['name']}")
        groups = ydb.deck_boss_lines(self.repo.db_path, self.deck_id)
        if not groups:
            self._add_plan_note(self.boss_lines, "Noch keine Kombos angelegt.")
        # Startbarkeit je Linie (>=1 ihrer Starter in der Starthand) und
        # Resilienz (Interruption-Branches) an jeder Linie anzeigen.
        play = ydb.deck_line_playability(self.repo.db_path, self.deck_id)
        for g in groups:
            self._add_plan_header(self.boss_lines, g["boss_name"] or "Ohne Boss")
            for line in g["lines"]:
                cov = (f"{line['covered']}/{line['total']}"
                       if line["total"] else "leer")
                label = f"{cov}  {line['name']}"
                tips = []
                pl = play.get(line["combo_id"])
                if pl and pl["starters"]:
                    label = f"{cov} · {pct(pl['hands'][5])}  {line['name']}"
                    tips.append(
                        f"Startbar (≥1 Starter der Linie): "
                        f"Hand 5 {pct(pl['hands'][5])} · "
                        f"Hand 6 {pct(pl['hands'][6])} — "
                        f"{pl['starters']} Starter-Baustein(e), "
                        f"{pl['copies']} Kopie(n) im Main Deck"
                    )
                    tips.append(
                        f"{often(pl['hands'][5], 'Starthänden mit 5 Karten')} "
                        "liegt mindestens ein Starter dieser Linie auf der Hand."
                    )
                else:
                    tips.append(
                        "Kein Baustein als Starter eingestuft — "
                        "Startbarkeit unbekannt (Rollen im Tab 'Kombos')."
                    )
                if line["variants"]:
                    label += f"  ↳{len(line['variants'])}"
                    tips.append("Branches: " + ", ".join(line["variants"]))
                else:
                    tips.append(
                        "Keine Interruption-Branches erfasst — die Linie "
                        "steht bei gegnerischer Störung ohne Plan B da."
                    )
                item = QListWidgetItem(label)
                item.setToolTip("\n".join(tips))
                item.setData(Qt.ItemDataRole.UserRole, line["combo_id"])
                self.boss_lines.addItem(item)

    def _refresh_leverage(self) -> None:
        """Hebel-Reiter: Was-wäre-wenn je Main-Deck-Karte (deck_what_if).
        Die Liste sortiert nach Starter-Gewinn bei +1 (Hand 5) — 'wo lohnt
        die nächste Kopie am meisten'; Karten am 3-Kopien-Limit stehen
        unten. Klick auf eine Zeile zeigt die volle Aufschlüsselung."""
        self.lever_base.setText("")
        self.lever_list.clear()
        self.lever_detail.setText("")
        if self.deck_id is None or not self.repo.exists():
            return
        res = ydb.deck_what_if(self.repo.db_path, self.deck_id)
        if res["deck_size"] == 0 or not res["cards"]:
            self.lever_base.setText("Main Deck ist leer.")
            return
        base = res["base"]
        base5 = base[5]
        self.lever_base.setText(
            f"Basis (Hand 5): ≥1 Starter {pct(base5['starter'])}  ·  "
            f"≥1 Handtrap {pct(base5['handtrap'])}\n"
            "Was ändert eine Kopie mehr oder weniger? ±1 verschiebt auch "
            "die Deckgröße — deshalb bewegen selbst Karten ohne Rolle die "
            "Werte. Klick auf eine Zeile zeigt Details."
        )

        def gain(c) -> float:
            return c["plus"][5]["starter"] - base5["starter"]

        def sort_key(c):
            name = (ydb.name_sort_key(c["name"]), c["name"])
            if c["plus"] is None:
                return (1, 0.0, name)
            return (0, -gain(c), name)

        for c in sorted(res["cards"], key=sort_key):
            roles = " [" + ", ".join(ROLE_DE[r] for r in c["roles"]) + "]" \
                if c["roles"] else ""
            if c["plus"] is None:
                text = f"{c['name']} ({c['copies']}x{roles}): 3-Kopien-Limit"
            else:
                # Die Kennzahl zeigen, die sich staerker bewegt (Handtraps
                # interessieren fuer Handtrap-Karten, sonst der Starter-Wert).
                d_start = gain(c)
                d_trap = c["plus"][5]["handtrap"] - base5["handtrap"]
                metric, d = ("starter", d_start)
                if abs(d_trap) > abs(d_start):
                    metric, d = ("handtrap", d_trap)
                label = "Starter" if metric == "starter" else "Handtrap"
                text = (
                    f"+1 {c['name']} ({c['copies']}x{roles}): {label} "
                    f"{pct(base5[metric])} → {pct(c['plus'][5][metric])}"
                )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, self._lever_detail_text(c, base))
            item.setToolTip(self._lever_tip(c, base5))
            self.lever_list.addItem(item)

    @staticmethod
    def _lever_tip(c: dict, base5: dict) -> str:
        """Hebel in Alltagssprache: wie viele von 100 Starthaenden (5 Karten)
        mit einer Kopie mehr einen Starter haetten."""
        if c["plus"] is None:
            return ("Schon 3 Kopien (über Main, Extra und Side) — eine "
                    "vierte ist nicht erlaubt.")
        d = c["plus"][5]["starter"] - base5["starter"]
        n = round(abs(d) * 100)
        if n == 0:
            return ("Eine Kopie mehr ändert die Starter-Chance kaum (weniger "
                    "als 1 von 100 Starthänden).")
        more = "mehr" if d > 0 else "weniger"
        return (f"Mit einer Kopie mehr hättest du in etwa {n} von 100 "
                f"Starthänden (5 Karten) {more} einen Starter.")

    @staticmethod
    def _lever_detail_text(c: dict, base: dict) -> str:
        """Volle Was-wäre-wenn-Aufschlüsselung einer Karte (beide
        Richtungen, beide Handgrößen, Starter/Handtrap/Brick)."""
        roles = " [" + ", ".join(ROLE_DE[r] for r in c["roles"]) + "]" \
            if c["roles"] else ""
        lines = [f"{c['name']} ({c['copies']}x{roles})"]
        for sign, vals in (("+1", c["plus"]), ("−1", c["minus"])):
            if vals is None:
                lines.append(f"{sign}: nicht möglich (3-Kopien-Limit)")
                continue
            for hand in sorted(vals):
                b, v = base[hand], vals[hand]
                lines.append(
                    f"{sign} · Hand {hand}:  "
                    f"Starter {pct(b['starter'])} → {pct(v['starter'])}  ·  "
                    f"Handtrap {pct(b['handtrap'])} → {pct(v['handtrap'])}  ·  "
                    f"Brick {pct(1 - b['starter'])} → {pct(1 - v['starter'])}"
                )
        return "\n".join(lines)

    def _show_lever_detail(self, current: QListWidgetItem, _previous=None) -> None:
        if current is None:
            self.lever_detail.setText("")
            return
        self.lever_detail.setText(current.data(Qt.ItemDataRole.UserRole) or "")

    def _open_line(self, item: QListWidgetItem) -> None:
        """Doppelklick auf eine Linie: zur Kombo im Kombos-Reiter springen."""
        combo_id = item.data(Qt.ItemDataRole.UserRole)
        if combo_id is None:
            return
        self.show_helper("Kombos")
        self._select_combo(combo_id)

    def _refresh_suggestions(self) -> None:
        """Vorschlaege aus dem Synergie-Graphen; die Luecken-Rolle (wenigste
        Kopien im Main Deck) steuert nur die Gruppierung, nie den Score."""
        self.gap_label.setText("")
        self.suggestion_list.clear()
        if self.deck_id is None or not self.repo.exists():
            return
        res = ydb.deck_suggestions(self.repo.db_path, self.deck_id)
        gap = res["gap_role"]
        if gap is None:
            self.gap_label.setText(
                "Engpass: unbekannt — noch keine Deck-Karte hat eine Rolle."
            )
        else:
            copies = res["role_copies"].get(gap, 0)
            self.gap_label.setText(
                f"Engpass: {ROLE_DE[gap]} ({copies} Kopien in Main + Extra)"
            )
        if not res["suggestions"]:
            self._add_plan_note(
                self.suggestion_list,
                "Keine Vorschläge — alle bekannten Karten stecken schon im "
                "Deck, oder es fehlen Kombos mit mehreren Bausteinen bzw. "
                "Referenz-Decks (Korpus…).",
            )
            return
        fills_gap = [s for s in res["suggestions"] if gap in s["roles"]]
        others = [s for s in res["suggestions"] if gap not in s["roles"]]
        for header, group in (
            (f"Füllt die Lücke: {ROLE_DE.get(gap, '')}", fills_gap),
            ("Weitere Vorschläge", others),
        ):
            if not group:
                continue
            self._add_plan_header(self.suggestion_list, header)
            for s in group:
                roles = ", ".join(ROLE_DE[r] for r in s["roles"])
                score = f"{s['score']:.1f}".replace(".", ",")
                item = QListWidgetItem(
                    f"{s['name']}  ({roles or 'uneingestuft'}) — Score {score}"
                )
                tip = [
                    f"in '{r['combo_name']}' zusammen mit {', '.join(r['with'])}"
                    for r in s["reasons"]
                ]
                if s["bridges"]:
                    tip.append("indirekt über " + ", ".join(s["bridges"]))
                if s["corpus"]:
                    partners = ", ".join(
                        f"{l['name']} ({l['decks']})" for l in s["corpus"]
                    )
                    tip.append(
                        f"Korpus ({s['corpus_total']} Referenz-Listen): "
                        f"stärkste Partner im Deck: {partners} "
                        "— (n) = gemeinsame Listen"
                    )
                item.setToolTip("\n".join(tip))
                item.setData(Qt.ItemDataRole.UserRole, s["card_id"])
                self.suggestion_list.addItem(item)

    def _open_suggestion(self, item: QListWidgetItem) -> None:
        """Doppelklick auf einen Vorschlag: Karte im DetailPanel zeigen."""
        card_id = item.data(Qt.ItemDataRole.UserRole)
        if card_id is None or self.open_card_callback is None:
            return
        self.open_card_callback(card_id)

    def _take_suggestion(self) -> None:
        """Gewaehlten Vorschlag ins aktive Deck (passende Zone)."""
        item = self.suggestion_list.currentItem()
        card_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        if card_id is None:
            return
        _added, msg = self.add_card(card_id)
        if msg:
            QMessageBox.information(self, "Deck", msg)

    # -- Starthand-Simulator ------------------------------------------------

    def _checked_sim_copies(self) -> list[int]:
        """Kopienzahlen der angekreuzten Karten im Starthand-Picker."""
        out = []
        for i in range(self.sim_cards.count()):
            it = self.sim_cards.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(it.data(SIM_COPIES_DATA))
        return out

    def _recompute_prob(self, *_a) -> None:
        """Live-Wahrscheinlichkeit für die angekreuzten Karten (5er/6er)."""
        if self.deck_id is None or not self.repo.exists():
            self.sim_prob.setText("")
            return
        copies = self._checked_sim_copies()
        if not copies:
            self.sim_prob.setText("Karten ankreuzen für die Wahrscheinlichkeit.")
            self.sim_prob.setToolTip("")
            return
        size = ydb.deck_counts(self.repo.db_path, self.deck_id)["main"]
        if self.sim_mode_cb.currentData():           # AND
            p5 = ydb.prob_open_all(size, copies, 5)
            p6 = ydb.prob_open_all(size, copies, 6)
            label = "alle zusammen"
        else:                                        # OR
            total = sum(copies)
            p5 = ydb.hypergeom_at_least(size, total, 5)
            p6 = ydb.hypergeom_at_least(size, total, 6)
            label = "mindestens eine"
        noun = "Karte" if len(copies) == 1 else "Karten"
        self.sim_prob.setText(
            f"P({len(copies)} {noun}, {label}):  "
            f"5er {pct(p5)}  ·  6er {pct(p6)}"
        )
        what = ("liegen alle angekreuzten Karten zusammen"
                if self.sim_mode_cb.currentData()
                else "liegt mindestens eine der angekreuzten Karten")
        if len(copies) == 1:
            what = "liegt die angekreuzte Karte"
        self.sim_prob.setToolTip(
            f"{often(p5, 'Starthänden mit 5 Karten')} {what} auf der Hand.\n"
            f"{often(p6, 'Starthänden mit 6 Karten')} ebenso.")

    def _fill_from_combo(self) -> None:
        """Bausteine der im Reiter 'Kombos' gewählten Kombo im Picker ankreuzen
        (nur die, die auch im Main Deck liegen)."""
        item = self.combo_list.currentItem()
        if item is None:
            self.sim_prob.setText("Erst im Reiter 'Kombos' eine Kombo wählen.")
            return
        combo_id = item.data(Qt.ItemDataRole.UserRole)
        piece_ids = {
            p["card_id"] for p in ydb.combo_cards(self.repo.db_path, combo_id)
        }
        self.sim_cards.blockSignals(True)
        for i in range(self.sim_cards.count()):
            it = self.sim_cards.item(i)
            in_combo = it.data(Qt.ItemDataRole.UserRole) in piece_ids
            it.setCheckState(
                Qt.CheckState.Checked if in_combo else Qt.CheckState.Unchecked
            )
        self.sim_cards.blockSignals(False)
        self._recompute_prob()

    def _draw_hand(self) -> None:
        """Eine zufällige Beispielhand aus dem Main Deck ziehen + Verdikt."""
        if self.deck_id is None or not self.repo.exists():
            return
        drawn = ydb.draw_sample_hand(
            self.repo.db_path, self.deck_id, self.sim_hand_cb.currentData()
        )
        self.sim_hand.clear()
        has_starter = False
        for c in drawn:
            tag = ""
            if c["roles"]:
                tag = "  [" + ", ".join(ROLE_DE[r] for r in c["roles"]) + "]"
                if "starter" in c["roles"]:
                    has_starter = True
            self.sim_hand.addItem(f"{c['name']}{tag}")
        if not drawn:
            self.sim_verdict.setText("Main Deck ist leer.")
        elif has_starter:
            self.sim_verdict.setText("✓ Hand enthält einen Starter.")
        else:
            self.sim_verdict.setText("✗ Brick: kein Starter in dieser Hand.")

    def _refresh_simulator(self) -> None:
        """Picker aus dem Main Deck neu befüllen; Häkchen bleiben erhalten,
        soweit die Karten noch im Main Deck liegen; die Hand wird geleert."""
        checked = {
            self.sim_cards.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.sim_cards.count())
            if self.sim_cards.item(i).checkState() == Qt.CheckState.Checked
        }
        self.sim_cards.blockSignals(True)
        self.sim_cards.clear()
        self.sim_hand.clear()
        self.sim_verdict.setText("")
        if self.deck_id is None or not self.repo.exists():
            self.sim_cards.blockSignals(False)
            self.sim_prob.setText("")
            self.sim_draw_btn.setEnabled(False)
            return
        cards = ydb.deck_main_cards(self.repo.db_path, self.deck_id)
        for c in cards:
            label = f"{c['name']}  ({c['copies']}x)"
            if c["roles"]:
                label += "  [" + ", ".join(ROLE_DE[r] for r in c["roles"]) + "]"
            it = QListWidgetItem(label)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(
                Qt.CheckState.Checked if c["card_id"] in checked
                else Qt.CheckState.Unchecked
            )
            it.setData(Qt.ItemDataRole.UserRole, c["card_id"])
            it.setData(SIM_COPIES_DATA, c["copies"])
            self.sim_cards.addItem(it)
        self.sim_cards.blockSignals(False)
        self.sim_draw_btn.setEnabled(bool(cards))
        self._recompute_prob()

    def _refresh_combos(self) -> None:
        current = self.combo_list.currentItem()
        keep = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.combo_list.clear()
        self.combo_pieces.clear()
        self.combo_steps.clear()
        if self.deck_id is None or not self.repo.exists():
            self.combo_list.set_hint(_NO_DECK_HINT)
            return
        self.combo_list.set_hint(
            "Keine Kombo zu diesem Deck. Kombos legst du im Tab „Kombos“ an — "
            "oder hier mit „Neue Kombo aus diesem Deck…“.")
        for c in ydb.combos_for_deck(self.repo.db_path, self.deck_id):
            if c["total"] == 0:
                label = f"{c['name']}  (keine Bausteine)"
            else:
                label = f"{c['name']}  —  {c['covered']}/{c['total']}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, c["combo_id"])
            self.combo_list.addItem(item)
        if keep is not None:
            self._select_combo(keep)

    def _on_combo_selected(self, current: QListWidgetItem, _previous=None) -> None:
        self.combo_pieces.clear()
        self.combo_steps.clear()
        if current is None or self.deck_id is None:
            return
        combo_id = current.data(Qt.ItemDataRole.UserRole)
        cov = ydb.combo_coverage(self.repo.db_path, combo_id, self.deck_id)
        for p in cov["pieces"]:
            mark = "\u2713" if p["missing"] == 0 else "\u2717"
            self.combo_pieces.addItem(
                f"{mark}  {p['name']}   {p['have']}/{p['needed']}"
            )
        steps = ydb.combo_steps(self.repo.db_path, combo_id)
        if steps:
            for s in steps:
                self.combo_steps.addItem(f"{s['step_no']}.  {s['text']}")
        else:
            self.combo_steps.addItem(note_item("(keine Schritte erfasst)"))

    def _select_combo(self, combo_id: int) -> bool:
        for i in range(self.combo_list.count()):
            if self.combo_list.item(i).data(Qt.ItemDataRole.UserRole) == combo_id:
                self.combo_list.setCurrentRow(i)
                return True
        return False

    def _add_missing(self) -> None:
        item = self.combo_list.currentItem()
        if item is None or self.deck_id is None:
            return
        combo_id = item.data(Qt.ItemDataRole.UserRole)
        cov = ydb.combo_coverage(self.repo.db_path, combo_id, self.deck_id)
        problems = []
        for p in cov["pieces"]:
            if p["missing"] > 0:
                added, msg = ydb.add_card_to_deck(
                    self.repo.db_path, self.deck_id, p["card_id"], count=p["missing"]
                )
                if added < p["missing"]:
                    problems.append(f"{p['name']}: {msg}")
        self.refresh()
        self._select_combo(combo_id)
        if problems:
            QMessageBox.information(
                self, "Nicht alle Bausteine hinzugefügt",
                "\n".join(problems),
            )

    def _new_combo_from_deck(self) -> None:
        """Kombo mit diesem Deck als Heimat-Deck anlegen; Bausteine kommen
        direkt aus den Deck-Karten statt über die Suche."""
        if self.deck_id is None:
            return
        dlg = ComboFromDeckDialog(self.repo, self.deck_id, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        combo_id = ydb.create_combo(
            self.repo.db_path, dlg.combo_name(), deck_id=self.deck_id
        )
        for cid in dlg.selected_card_ids():
            ydb.add_combo_card(self.repo.db_path, combo_id, cid, 1)
        self.refresh()
        if self.open_combo_callback is not None:
            self.open_combo_callback(combo_id)

    # -- Aktionen aus den Zonen ---------------------------------------------

    # -- Gemeinsame Knopfleiste ---------------------------------------------

    def selected_zone(self) -> str | None:
        """Zone mit der gewaehlten Karte (Ziel von −1/+1/Entfernen/Verschieben)."""
        return self._active_zone

    def _on_zone_current(self, zone: str, item) -> None:
        """Karte in 'zone' angewaehlt: Auswahl der anderen Zonen aufheben,
        damit die Knopfleiste eindeutig wirkt."""
        has_card = (item is not None
                    and item.data(Qt.ItemDataRole.UserRole) is not None)
        if has_card:
            self._active_zone = zone
            for other, panel in self.panels.items():
                if other != zone and panel.list.currentItem() is not None:
                    panel.list.blockSignals(True)
                    panel.list.setCurrentItem(None)
                    panel.list.clearSelection()
                    panel.list.blockSignals(False)
        elif self._active_zone == zone:
            self._active_zone = None
        self._update_card_buttons()

    def _update_card_buttons(self) -> None:
        """Aktionen (und damit Knoepfe + Rechtsklick-Menue) an die aktive
        Zone anpassen."""
        zone = self._active_zone
        for act in self.card_actions.values():
            act.setEnabled(zone is not None)
        move = self.card_actions["move"]
        if zone == "side":
            move.setText("\u2192 Deck")
            move.setToolTip("Zurück ins Main bzw. Extra Deck")
        else:
            move.setText("\u2192 Side")
            move.setToolTip("Eine Kopie ins Side Deck verschieben")

    def card_context_menu(self, parent) -> QMenu:
        """Rechtsklick-Menue einer Zonen-Karte: dieselben Aktionen wie die
        Knopfleiste, dazu die Kartendetails."""
        menu = QMenu(parent)
        menu.setToolTipsVisible(True)
        for key in ("plus", "minus", "move", "remove"):
            menu.addAction(self.card_actions[key])
        menu.addSeparator()
        zone = self._active_zone
        cid = self.panels[zone].selected_card_id() if zone else None
        details = menu.addAction("Details…")
        details.triggered.connect(lambda: self.open_card_detail(cid))
        return menu

    # -- Ziehen & Ablegen ---------------------------------------------------

    def _natural_zone(self, card_id: int) -> str | None:
        card = self.repo.get_card(card_id)
        return None if card is None else ydb.deck_zone_for(card["frame_type"], card["type"])

    def can_drop(self, card_id: int, from_zone: str, to_zone: str) -> bool:
        if self.deck_id is None:
            return False
        natural = self._natural_zone(card_id)
        return natural is not None and drop_target_ok(natural, from_zone, to_zone)

    def drop_card(self, card_id: int, from_zone: str, to_zone: str,
                  all_copies: bool = False) -> int:
        """Gezogene Karte verschieben: eine Kopie, mit all_copies alle aus
        der Quellzone. Rueckgabe: verschobene Kopien."""
        if not self.can_drop(card_id, from_zone, to_zone):
            return 0
        count = 1
        if all_copies:
            count = next((r["quantity"] for r in ydb.deck_cards(
                self.repo.db_path, self.deck_id, from_zone)
                if r["card_id"] == card_id), 1)
        moved, msg = ydb.move_deck_card(
            self.repo.db_path, self.deck_id, card_id, from_zone, to_zone, count)
        self.refresh()
        if moved:
            self._select_in_zone(to_zone, card_id)
            card = self.repo.get_card(card_id)
            name = (card["name_de"] or card["name"]) if card else str(card_id)
            navigation.show_status(
                f"{moved}× {name} → {ZONE_LABELS[to_zone]}")
        elif msg:
            navigation.show_status(msg)
        return moved

    def _select_in_zone(self, zone: str, card_id: int) -> None:
        lst = self.panels[zone].list
        for i in range(lst.count()):
            if lst.item(i).data(Qt.ItemDataRole.UserRole) == card_id:
                lst.setCurrentRow(i)
                return

    def palette_commands(self) -> list[tuple]:
        """Befehle fuer die Befehlspalette (Strg+K) ausserhalb der Menues."""
        return [
            ("Neues Deck", self._new_deck, "Leeres Deck anlegen"),
            ("Karte hinzufügen…", lambda: self.add_card_dialog(None),
             "Karte suchen und ins Main/Extra Deck legen"),
            ("Karte ins Side Deck…", lambda: self.add_card_dialog("side"), ""),
        ]

    def _add_clicked(self) -> None:
        """„+ Karte hinzufügen“: mit Strg ins Side Deck."""
        ctrl = bool(QApplication.keyboardModifiers()
                    & Qt.KeyboardModifier.ControlModifier)
        self.add_card_dialog("side" if ctrl else None)

    def _on_card_action(self, action: str) -> None:
        zone = self._active_zone
        if zone is None:
            return
        if action == "minus":
            self.adjust(zone, -1)
        elif action == "plus":
            self.adjust(zone, +1)
        elif action == "remove":
            self.remove(zone)
        elif zone == "side":
            self.move_from_side()
        else:
            self.move(zone, "side")

    def _fit_side_zone(self, total: int) -> None:
        """Leeres Side Deck schmal halten -- der Platz geht an Main/Extra."""
        side = self.panels["side"]
        self._zones_layout.setStretchFactor(side, 2 if total else 1)

    def adjust(self, zone: str, delta: int) -> None:
        cid = self.panels[zone].selected_card_id()
        if cid is None or self.deck_id is None:
            return
        ydb.change_deck_quantity(self.repo.db_path, self.deck_id, cid, zone, delta)
        self.refresh()

    def remove(self, zone: str) -> None:
        cid = self.panels[zone].selected_card_id()
        if cid is None or self.deck_id is None:
            return
        ydb.remove_deck_card(self.repo.db_path, self.deck_id, cid, zone)
        self.refresh()

    def move(self, from_zone: str, to_zone: str) -> None:
        cid = self.panels[from_zone].selected_card_id()
        if cid is None or self.deck_id is None:
            return
        ydb.move_deck_card(self.repo.db_path, self.deck_id, cid, from_zone, to_zone)
        self.refresh()

    def move_from_side(self) -> None:
        cid = self.panels["side"].selected_card_id()
        if cid is None or self.deck_id is None:
            return
        card = self.repo.get_card(cid)
        if card is None:
            return
        natural = ydb.deck_zone_for(card["frame_type"], card["type"])
        ydb.move_deck_card(self.repo.db_path, self.deck_id, cid, "side", natural)
        self.refresh()

    def add_card_dialog(self, zone: str | None) -> None:
        """Karte suchen und hinzufuegen; zone=None ordnet Main/Extra nach der
        Kartenart zu, "side" legt ins Side Deck."""
        if self.deck_id is None:
            return
        dlg = CardSearchDialog(self.repo, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        card_id = dlg.chosen_card_id()
        if card_id is None:
            return
        _added, msg = ydb.add_card_to_deck(
            self.repo.db_path, self.deck_id, card_id, zone
        )
        if msg:
            QMessageBox.information(self, "Deck", msg)
        self.refresh()

    # -- Karte per card_id ins aktive Deck ----------------------------------

    def add_card(self, card_id: int, to_side: bool = False):
        if self.deck_id is None:
            QMessageBox.information(
                self, "Kein Deck",
                "Bitte zuerst im Tab 'Deck' ein Deck anlegen oder auswählen.",
            )
            return (0, "")
        zone = "side" if to_side else None
        added, msg = ydb.add_card_to_deck(
            self.repo.db_path, self.deck_id, card_id, zone
        )
        self.refresh()
        return added, msg
