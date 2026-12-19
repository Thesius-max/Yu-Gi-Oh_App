"""Sammlungs-Tab: Bestand je Karte mit Filtern, Export und Inline-Menge.

Die Datenbank speichert je Druck (Set/Sprache/Edition/Zustand); die Tabelle
zeigt **je Karte eine Zeile** mit Gesamtmenge und der Aufschluesselung nach
Drucken. Die Menge ist direkt editierbar, solange es nur einen Druck gibt;
sonst -- und ueber die Spalte 'Drucke' -- pflegt CollectionPrintsDialog die
einzelnen Drucke (Set/Sprache aendern fuehrt gleiche Drucke zusammen).
Editoren entstehen erst beim Bearbeiten (Delegates statt Widgets je Zeile
-- Performance); Kopfzeilen gruppieren nach Kartenklasse.
"""

from __future__ import annotations

import html
import os

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton,
    QMenu, QRadioButton, QSpinBox,
    QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget
)

import yugioh_db as ydb

from . import navigation
from .carddetail import CardDetailDialog, CardSearchDialog, PrintPicker
from .exporting import (
    resolve_export_path, write_csv_file, write_text_file, write_text_pdf
)
from .images import HoverCardPreview, attach_table_preview, pos_over_item_text
from .labels import (
    ATTR_DE, COLLECTION_CARD_ID, COLLECTION_CLASS_DE, COLLECTION_CLASS_ORDER, pct,
)
from .repository import CardRepository
from .theme import GROUP_HEADER_BG, GROUP_HEADER_FG, UNTRANSLATED_FG
from .widgets import action_button, menu_button


# ---------------------------------------------------------------------------
# Sammlungsverwaltung (eigener Tab)
# ---------------------------------------------------------------------------

# Sicherung der DB vor "Sammlung ersetzen" (neben der DB, je Import ueberschrieben).
IMPORT_BACKUP_SUFFIX = ".bak-vor-import"

class _QuantityDelegate(QStyledItemDelegate):
    """Spinbox-Editor *nach Bedarf* fuer Mengen-Spalten -- statt eines
    persistenten QSpinBox je Zeile, das bei mehreren hundert Eintraegen den
    Tabellen-Neuaufbau spuerbar bremst (~65 ms fuer 700 Zeilen). Der Editor
    entsteht erst beim Bearbeiten einer Zelle."""

    def createEditor(self, parent, option, index):
        sb = QSpinBox(parent)
        sb.setRange(1, 9999)
        sb.setFrame(False)
        return sb

    def setEditorData(self, editor, index):
        try:
            editor.setValue(int(index.data(Qt.ItemDataRole.EditRole)))
        except (TypeError, ValueError):
            editor.setValue(1)

    def setModelData(self, editor, model, index):
        editor.interpretText()
        model.setData(index, editor.value(), Qt.ItemDataRole.EditRole)


_SET_SEP = " · "            # Editor-Eintrag "Code · Set-Name"


class _SetDelegate(QStyledItemDelegate):
    """Editierbare Set-Auswahl: die bekannten Sets der Karte, Codes in der
    Sprache der Zeile (Deutsch, wenn keine gesetzt ist); eigener Text bleibt
    moeglich. Gespeichert wird nur der Code. 'context(row)' liefert
    (card_id, sprache) der Zeile."""

    def __init__(self, parent, db_path: str, context):
        super().__init__(parent)
        self.db_path = db_path
        self.context = context

    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        cb.setEditable(True)
        cb.setFrame(False)
        card_id, lang = self.context(index.row())
        cb.addItem("")
        for s in ydb.card_set_choices(self.db_path, card_id):
            cb.addItem(ydb.localize_set_code(s["code"], lang or "DE") + _SET_SEP + s["name"])
        return cb

    def setEditorData(self, editor, index):
        code = index.data(Qt.ItemDataRole.EditRole) or ""
        for i in range(editor.count()):
            if editor.itemText(i).split(_SET_SEP)[0] == code:
                editor.setCurrentIndex(i)
                return
        editor.setEditText(code)

    def setModelData(self, editor, model, index):
        code = editor.currentText().split(_SET_SEP)[0].strip()
        model.setData(index, code, Qt.ItemDataRole.EditRole)


class _LanguageDelegate(QStyledItemDelegate):
    """Sprache des Drucks: leer, DE oder EN."""

    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        cb.setFrame(False)
        cb.addItem("—", "")
        for key, label in ydb.PRINT_LANGUAGES:
            cb.addItem(f"{key} ({label})", key)
        return cb

    def setEditorData(self, editor, index):
        idx = editor.findData(index.data(Qt.ItemDataRole.EditRole) or "")
        editor.setCurrentIndex(max(idx, 0))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentData() or "", Qt.ItemDataRole.EditRole)


class _RarityDelegate(QStyledItemDelegate):
    """Seltenheit des Drucks: die Seltenheiten der Karte im Set der Zeile
    (aus den Kartendaten), leer = keine Angabe; eigener Text bleibt
    moeglich. 'context(row)' liefert (card_id, set_code) der Zeile."""

    def __init__(self, parent, db_path: str, context):
        super().__init__(parent)
        self.db_path = db_path
        self.context = context

    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        cb.setEditable(True)
        cb.setFrame(False)
        card_id, set_code = self.context(index.row())
        cb.addItem("")
        for rarity in ydb.card_set_rarities(self.db_path, card_id, set_code):
            cb.addItem(rarity)
        return cb

    def setEditorData(self, editor, index):
        value = index.data(Qt.ItemDataRole.EditRole) or ""
        idx = editor.findText(value)
        if idx >= 0:
            editor.setCurrentIndex(idx)
        else:
            editor.setEditText(value)

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText().strip(), Qt.ItemDataRole.EditRole)


class _ChoiceDelegate(QStyledItemDelegate):
    """Editierbare Auswahl mit Kuerzel + Langname ('NM — Near Mint');
    gespeichert wird das Kuerzel, eigener Text bleibt moeglich, leer = keine
    Angabe. Fuer Edition und Zustand eines Drucks."""

    def __init__(self, parent, choices):
        super().__init__(parent)
        self.choices = tuple(choices)

    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        cb.setEditable(True)
        cb.setFrame(False)
        cb.addItem("", "")
        for key, label in self.choices:
            cb.addItem(f"{key} — {label}", key)
        return cb

    def setEditorData(self, editor, index):
        value = index.data(Qt.ItemDataRole.EditRole) or ""
        idx = editor.findData(value)
        if idx >= 0:
            editor.setCurrentIndex(idx)
        else:
            editor.setEditText(value)

    def setModelData(self, editor, model, index):
        text = editor.currentText().strip()
        idx = editor.findText(text)
        value = editor.itemData(idx) if idx >= 0 else text.split(" — ")[0].strip()
        model.setData(index, value or "", Qt.ItemDataRole.EditRole)


class CollectionPrintsDialog(QDialog):
    """Die Drucke einer Karte pflegen: Set, Sprache, Seltenheit, Menge,
    Edition, Zustand und Notiz je Druck; Druck hinzufuegen oder entfernen.
    Schreibt sofort; macht ein Set-/Sprach-/Seltenheitswechsel einen Druck zu einem
    vorhandenen, werden beide zusammengefuehrt. 'changed' meldet dem
    Aufrufer, dass die Sammlung neu zu laden ist."""

    COLUMNS = ["Set", "Sprache", "Seltenheit", "Menge", "Edition", "Zustand", "Notiz"]
    COL_SET, COL_LANG, COL_RARITY, COL_QTY, COL_EDITION, COL_CONDITION, COL_NOTES =         range(7)
    # Spalten, die zur Identitaet eines Drucks gehoeren (Aenderung kann
    # zusammenfuehren); die Notiz gehoert nicht dazu.
    _IDENTITY_COLS = (0, 1, 2, 4, 5)

    def __init__(self, repo: CardRepository, card_id: int, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.card_id = card_id
        self.changed = False
        card = repo.get_card(card_id)
        name = (card["name_de"] or card["name"]) if card else str(card_id)
        self.setWindowTitle(f"Drucke — {name}")
        self.resize(760, 380)
        lay = QVBoxLayout(self)
        self.total = QLabel()
        lay.addWidget(self.total)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.table.setItemDelegateForColumn(
            self.COL_SET, _SetDelegate(self.table, repo.db_path, self._row_context))
        self.table.setItemDelegateForColumn(self.COL_LANG, _LanguageDelegate(self.table))
        self.table.setItemDelegateForColumn(
            self.COL_RARITY,
            _RarityDelegate(self.table, repo.db_path, self._rarity_context))
        self.table.setItemDelegateForColumn(self.COL_QTY, _QuantityDelegate(self.table))
        self.table.setItemDelegateForColumn(
            self.COL_EDITION, _ChoiceDelegate(self.table, ydb.PRINT_EDITIONS))
        self.table.setItemDelegateForColumn(
            self.COL_CONDITION, _ChoiceDelegate(self.table, ydb.PRINT_CONDITIONS))
        self.table.horizontalHeader().setSectionResizeMode(
            self.COL_SET, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, stretch=1)

        add_row = QHBoxLayout()
        self.picker = PrintPicker(repo)
        self.picker.load(card_id)
        self.add_qty = QSpinBox()
        self.add_qty.setRange(1, 99)
        add_btn = QPushButton("+ Druck")
        add_btn.clicked.connect(self._add_print)
        add_row.addWidget(self.picker, stretch=1)
        add_row.addWidget(self.add_qty)
        add_row.addWidget(add_btn)
        lay.addLayout(add_row)

        row = QHBoxLayout()
        hint = QLabel("Doppelklick auf eine Zelle zum Ändern.")
        hint.setObjectName("HintLabel")
        row.addWidget(hint, stretch=1)
        self.remove_btn = QPushButton("Druck entfernen")
        self.remove_btn.clicked.connect(self._remove_print)
        row.addWidget(self.remove_btn)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.reload()

    def _row_context(self, row: int):
        return self.card_id, self.table.item(row, self.COL_LANG).text() or None

    def _rarity_context(self, row: int):
        return self.card_id, self.table.item(row, self.COL_SET).text() or None

    def _entry_at(self, row: int):
        item = self.table.item(row, self.COL_SET) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def reload(self, select: int | None = None) -> None:
        prints = ydb.list_collection(self.repo.db_path, card_id=self.card_id)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        try:
            for p in prints:
                r = self.table.rowCount()
                self.table.insertRow(r)
                cells = [p["set_code"] or "", p["language"] or "",
                         p["rarity"] or "", None,
                         p["edition"] or "", p["condition"] or "", p["notes"] or ""]
                for col, value in enumerate(cells):
                    item = QTableWidgetItem()
                    if col == self.COL_QTY:
                        item.setData(Qt.ItemDataRole.EditRole, int(p["quantity"]))
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    else:
                        item.setText(value)
                    self.table.setItem(r, col, item)
                self.table.item(r, self.COL_SET).setData(
                    Qt.ItemDataRole.UserRole, p["entry_id"])
                if p["entry_id"] == select:
                    self.table.setCurrentCell(r, self.COL_SET)
        finally:
            self.table.blockSignals(False)
        total = sum(p["quantity"] for p in prints)
        self.total.setText(f"{total} Exemplar(e) in {len(prints)} Druck(en)")
        self.remove_btn.setEnabled(bool(prints))

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        row = item.row()
        entry_id = self._entry_at(row)
        if entry_id is None:
            return
        if item.column() == self.COL_QTY:
            try:
                value = int(item.data(Qt.ItemDataRole.EditRole))
            except (TypeError, ValueError):
                return
            if value >= 1:
                ydb.set_collection_quantity(self.repo.db_path, entry_id, value)
                self.changed = True
                QTimer.singleShot(0, lambda: self.reload(entry_id))
            return
        if item.column() == self.COL_NOTES:
            ydb.set_collection_notes(self.repo.db_path, entry_id, item.text())
            self.changed = True
            return
        if item.column() not in self._IDENTITY_COLS:
            return

        def text(col):
            return self.table.item(row, col).text().strip() or None

        code, lang, rarity = text(self.COL_SET), text(self.COL_LANG), text(self.COL_RARITY)
        if item.column() == self.COL_LANG:
            code = ydb.localize_set_code(code, lang)
        elif code and not lang and ydb.localize_set_code(code, "EN") != code:
            lang = "DE"                       # deutscher Code ohne Sprache
        kept = ydb.update_collection_print(
            self.repo.db_path, entry_id, code, lang, rarity=rarity,
            edition=text(self.COL_EDITION), condition=text(self.COL_CONDITION))
        self.changed = True
        # Nicht im itemChanged-Handler die Tabelle umbauen -- erst danach.
        QTimer.singleShot(0, lambda: self.reload(kept))

    def _add_print(self) -> None:
        code, lang, rarity = self.picker.values()
        entry = ydb.add_to_collection(self.repo.db_path, self.card_id,
                                      self.add_qty.value(), set_code=code,
                                      language=lang, rarity=rarity)
        self.changed = True
        self.reload(entry)

    def _remove_print(self) -> None:
        entry_id = self._entry_at(self.table.currentRow())
        if entry_id is None:
            return
        reply = QMessageBox.question(self, "Druck entfernen",
                                     "Diesen Druck aus der Sammlung entfernen?")
        if reply == QMessageBox.StandardButton.Yes:
            ydb.remove_collection_entry(self.repo.db_path, entry_id)
            self.changed = True
            self.reload()


class _SortItem(QTableWidgetItem):
    """Tabellenzelle, die nach ihrem Sortierwert (UserRole) statt nach dem
    angezeigten Text sortiert -- '9 %' vor '10 %', Namen nach name_sort_key."""

    def __init__(self, text: str, key):
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, key)
        self.setFlags(self.flags() & ~Qt.ItemFlag.ItemIsEditable)

    def __lt__(self, other):
        try:
            return self.data(Qt.ItemDataRole.UserRole) < other.data(Qt.ItemDataRole.UserRole)
        except TypeError:
            return super().__lt__(other)


class SetOverviewDialog(QDialog):
    """Sammlung je Set: Kuerzel, Set-Name, Besitz x/y, Anteil und wie viele
    davon als Druck genau dieses Sets erfasst sind. Spaltenkoepfe sortieren;
    Doppelklick (oder 'Sammlung zeigen') waehlt das Set -> 'chosen' (Kuerzel)
    und der Aufrufer filtert die Sammlung darauf."""

    COLUMNS = ["Set", "Name", "Besitz", "Anteil", "Druck aus dem Set", "Seltenheiten"]

    def __init__(self, repo: CardRepository, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sammlung je Set")
        self.resize(720, 520)
        self.chosen: str | None = None
        self.repo = repo
        self._sets = ydb.collection_set_overview(repo.db_path)
        lay = QVBoxLayout(self)
        info = QLabel(
            f"{len(self._sets)} Sets mit mindestens einer eigenen Karte. "
            "„Besitz“ zählt Karten des Sets, die du in irgendeinem Druck hast; "
            "„Druck aus dem Set“ nur erfasste Drucke genau dieses Sets; "
            "„Seltenheiten“ zählt Karte + Seltenheit, die du als Druck dieses "
            "Sets mit Seltenheit erfasst hast.")
        info.setWordWrap(True)
        info.setObjectName("HintLabel")
        lay.addWidget(info)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Set oder Kürzel filtern …")
        self.filter.textChanged.connect(self._apply_filter)
        lay.addWidget(self.filter)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 80), (2, 80), (3, 70), (4, 120), (5, 100)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(col, width)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._choose(r))
        lay.addWidget(self.table, stretch=1)
        row = QHBoxLayout()
        row.addStretch()
        self.missing_btn = QPushButton("Fehlende Karten…")
        self.missing_btn.setToolTip("Karten oder Seltenheiten des gewählten Sets, "
                                    "die dir noch fehlen")
        self.missing_btn.clicked.connect(
            lambda: self.open_missing(self.table.currentRow()))
        show_btn = QPushButton("Sammlung zeigen")
        show_btn.clicked.connect(lambda: self._choose(self.table.currentRow()))
        close = QPushButton("Schließen")
        close.clicked.connect(self.reject)
        row.addWidget(self.missing_btn)
        row.addWidget(show_btn)
        row.addWidget(close)
        lay.addLayout(row)
        self._fill()

    def _fill(self) -> None:
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self._sets))
        for r, s in enumerate(self._sets):
            cells = (
                _SortItem(s["prefix"], s["prefix"]),
                _SortItem(s["name"], ydb.name_sort_key(s["name"])),
                _SortItem(f"{s['owned']}/{s['total']}", (s["owned"], s["total"])),
                _SortItem(pct(s["pct"]), s["pct"]),
                _SortItem(str(s["owned_print"]), s["owned_print"]),
                _SortItem(f"{s['rarity_owned']}/{s['rarity_total']}",
                          (s["rarity_owned"], s["rarity_total"])),
            )
            cells[3].setToolTip(
                f"Du besitzt {s['owned']} der {s['total']} Karten dieses Sets "
                "(irgendein Druck je Karte genügt).")
            for col, item in enumerate(cells):
                self.table.setItem(r, col, item)
        # Sortierung erst nach dem Fuellen einschalten (sonst sortiert jede
        # setItem-Zeile neu); Start: Anteil absteigend wie die Datenschicht.
        self.table.horizontalHeader().setSortIndicator(3, Qt.SortOrder.DescendingOrder)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSortIndicatorShown(True)

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().casefold()
        for r in range(self.table.rowCount()):
            hay = (self.table.item(r, 0).text() + " " + self.table.item(r, 1).text()).casefold()
            self.table.setRowHidden(r, bool(needle) and needle not in hay)

    def _choose(self, row: int) -> None:
        if row < 0 or self.table.item(row, 0) is None:
            return
        self.chosen = self.table.item(row, 0).text()
        self.accept()

    def open_missing(self, row: int, by_rarity: bool = False) -> None:
        """Fehlende Karten (by_rarity: Seltenheiten) des Sets in Zeile 'row'."""
        if row < 0 or self.table.item(row, 0) is None:
            return
        dlg = SetMissingDialog(self.repo, self.table.item(row, 0).text(), self,
                               by_rarity=by_rarity)
        dlg.exec()
        dlg.deleteLater()


class SetMissingDialog(QDialog):
    """Was in einem Set fehlt, umschaltbar: fehlende Karten (kein Druck
    vorhanden; Set-Nummer, Name, Seltenheiten) oder fehlende Seltenheiten
    (Karte + Seltenheit ohne eigenen Druck dieses Sets in genau der
    Seltenheit). Doppelklick zeigt die Karte, Export (.txt/.pdf/.csv) und
    Wunschliste folgen der Ansicht."""

    COLUMNS = ["Set-Nr.", "Name", "Seltenheiten"]
    RARITY_COLUMNS = ["Set-Nr.", "Name", "Seltenheit", "Im Bestand"]

    def __init__(self, repo: CardRepository, prefix: str, parent=None,
                 by_rarity: bool = False):
        super().__init__(parent)
        self.repo = repo
        self.prefix = prefix
        self.items: list[dict] = []
        self.resize(720, 520)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Zeigen:"))
        self.mode_cb = QComboBox()
        self.mode_cb.addItem("fehlende Karten", False)
        self.mode_cb.addItem("fehlende Seltenheiten", True)
        self.mode_cb.setToolTip(
            "Fehlende Seltenheiten: jede Seltenheit des Sets, die du nicht als "
            "Druck dieses Sets mit genau dieser Seltenheit erfasst hast "
            "(Seltenheit über „Drucke“ bzw. beim Hinzufügen)")
        top.addWidget(self.mode_cb)
        top.addStretch()
        lay.addLayout(top)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self._hover = attach_table_preview(self.table, 1)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.cellDoubleClicked.connect(self._open_card)
        lay.addWidget(self.table, stretch=1)
        row = QHBoxLayout()
        row.addStretch()
        self.wish_btn = QPushButton("Auf die Wunschliste")
        self.wish_btn.clicked.connect(self.add_to_wishlist)
        self.export_btn = QPushButton("Exportieren…")
        self.export_btn.clicked.connect(self._export)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        row.addWidget(self.wish_btn)
        row.addWidget(self.export_btn)
        row.addWidget(close)
        lay.addLayout(row)
        self.mode_cb.setCurrentIndex(1 if by_rarity else 0)
        self.mode_cb.currentIndexChanged.connect(self.reload)
        self.reload()

    @property
    def cards(self) -> list[dict]:
        """Alias aus der Zeit vor der Seltenheits-Ansicht."""
        return self.items

    def by_rarity(self) -> bool:
        return bool(self.mode_cb.currentData())

    def reload(self, *_a) -> None:
        rar = self.by_rarity()
        db, prefix = self.repo.db_path, self.prefix
        self.items = (ydb.set_missing_rarities(db, prefix) if rar
                      else ydb.set_missing_cards(db, prefix))
        self.setWindowTitle(
            f"Fehlende {'Seltenheiten' if rar else 'Karten'} — {prefix}")
        if rar:
            self.info.setText(
                f"{len(self.items)} Druck(e) aus {prefix} fehlen dir in dieser "
                "Seltenheit. Gezählt werden nur Drucke dieses Sets mit erfasster "
                "Seltenheit." if self.items else
                f"Du hast alle Seltenheiten aus {prefix} als Druck erfasst.")
        else:
            self.info.setText(
                f"{len(self.items)} Karte(n) aus {prefix} fehlen in deiner Sammlung."
                if self.items else f"Du besitzt alle Karten aus {prefix}.")
        columns = self.RARITY_COLUMNS if rar else self.COLUMNS
        self.table.clearContents()
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels(columns)
        self.table.setRowCount(len(self.items))
        header = self.table.horizontalHeader()
        for col in range(len(columns)):
            header.setSectionResizeMode(
                col, QHeaderView.ResizeMode.Stretch if col == 1
                else QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 120)
        self.table.setColumnWidth(2, 180 if rar else 220)
        if rar:
            self.table.setColumnWidth(3, 90)
        for r, c in enumerate(self.items):
            if rar:
                cells = (", ".join(c["codes"]), c["name"], c["rarity"],
                         str(c["owned"]) if c["owned"] else "—")
            else:
                cells = (", ".join(c["codes"]), c["name"],
                         ", ".join(ydb.rarity_short(x) for x in c["rarities"]))
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 1:
                    item.setData(Qt.ItemDataRole.UserRole, c["card_id"])
                    item.setToolTip(c["name_en"])
                if col == 2:
                    item.setToolTip(c["rarity"] if rar else ", ".join(c["rarities"]))
                if col == 3 and c["have"]:
                    item.setToolTip("Im Set erfasst: " + ", ".join(c["have"]))
                self.table.setItem(r, col, item)
        self.wish_btn.setToolTip(
            "Markierte Einträge (ohne Auswahl: alle) auf die Wunschliste — je "
            "fehlender Seltenheit eine Kopie mehr, die Seltenheit als Notiz"
            if rar else
            "Markierte Karten (ohne Auswahl: alle) je einmal auf die Wunschliste setzen")
        self.wish_btn.setEnabled(bool(self.items))
        self.export_btn.setEnabled(bool(self.items))

    def _open_card(self, row: int, _col: int = 0) -> None:
        item = self.table.item(row, 1)
        if item is not None:
            navigation.open_card(item.data(Qt.ItemDataRole.UserRole))

    def add_to_wishlist(self) -> int:
        """Markierte (ohne Auswahl: alle) Eintraege auf die Wunschliste.
        Karten-Ansicht: Ziel 1 je Karte. Seltenheiten: Ziel = Bestand +
        Anzahl gewaehlter Seltenheiten der Karte, Notiz „RA01: Secret Rare“."""
        rows = sorted({i.row() for i in self.table.selectedItems()}) or range(
            self.table.rowCount())
        chosen = [self.items[r] for r in rows]
        if self.by_rarity():
            per_card: dict[int, list[dict]] = {}
            for c in chosen:
                per_card.setdefault(c["card_id"], []).append(c)
            ydb.add_many_to_wishlist(self.repo.db_path, [
                (cid, cs[0]["owned"] + len(cs),
                 f"{self.prefix}: " + ", ".join(c["rarity"] for c in cs))
                for cid, cs in per_card.items()])
            n = len(per_card)
        else:
            ydb.add_many_to_wishlist(self.repo.db_path,
                                     [(c["card_id"], 1) for c in chosen])
            n = len(chosen)
        msg = f"{n} Karte(n) aus {self.prefix} auf der Wunschliste"
        self.info.setText(msg)
        navigation.show_status(msg)
        return n

    def _export(self) -> None:
        rar = self.by_rarity()
        what = "Seltenheiten" if rar else "Karten"
        path, selected = QFileDialog.getSaveFileName(
            self, f"Fehlende {what} exportieren",
            f"fehlend-{'seltenheiten-' if rar else ''}{self.prefix}.txt",
            "Textdatei (*.txt);;PDF-Datei (*.pdf);;CSV für Excel (*.csv)")
        if not path:
            return
        path, ext = resolve_export_path(
            path, selected, {"PDF": ".pdf", "CSV": ".csv", "Text": ".txt"}, ".txt")
        db = self.repo.db_path
        try:
            if ext == ".csv":
                write_csv_file(path, ydb.export_set_missing_csv(db, self.prefix, by_rarity=rar))
            else:
                text = ydb.export_set_missing_text(db, self.prefix, by_rarity=rar)
                (write_text_pdf if ext == ".pdf" else write_text_file)(path, text)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export fehlgeschlagen", str(exc))
            return
        navigation.show_status(f"Fehlende {what} exportiert nach {path}")


def _export_list(parent, title: str, default: str, text_fn, csv_fn) -> None:
    """Gemeinsamer Export fuer Wunsch-/Ueberschussliste: .txt, .pdf oder .csv."""
    path, selected = QFileDialog.getSaveFileName(
        parent, title, default,
        "Textdatei (*.txt);;PDF-Datei (*.pdf);;CSV für Excel (*.csv)")
    if not path:
        return
    path, ext = resolve_export_path(
        path, selected, {"PDF": ".pdf", "CSV": ".csv", "Text": ".txt"}, ".txt")
    try:
        if ext == ".csv":
            write_csv_file(path, csv_fn())
        else:
            (write_text_pdf if ext == ".pdf" else write_text_file)(path, text_fn())
    except (OSError, ValueError) as exc:
        QMessageBox.warning(parent, "Export fehlgeschlagen", str(exc))
        return
    navigation.show_status(f"{title.split(' ')[0]} exportiert nach {path}")


class WishlistDialog(QDialog):
    """Wunschliste pflegen: Ziel-Menge (so viele willst du insgesamt
    besitzen) und Notiz je Karte, Karten hinzufuegen/entfernen, erfuellte
    Wuensche aufraeumen, exportieren. Fehlende Wuensche erscheinen auch in
    der Einkaufsliste des Deck-Tabs. 'Für' zeigt, in welchen eigenen Decks
    eine Karte steckt; die Deck-Auswahl oben filtert danach (auch den
    Export)."""

    COLUMNS = ["Karte", "Wunsch", "Im Bestand", "Fehlt", "Für Decks", "Notiz"]
    COL_QTY, COL_DECKS, COL_NOTES = 1, 4, 5
    NO_DECK = -1                    # Daten des Eintrags „ohne Deck“

    def __init__(self, repo: CardRepository, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.setWindowTitle("Wunschliste")
        self.resize(820, 520)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        top.addWidget(self.summary, stretch=1)
        top.addWidget(QLabel("Deck:"))
        self.deck_cb = QComboBox()
        self.deck_cb.addItem("(alle)", None)
        for d in ydb.list_decks(repo.db_path):
            self.deck_cb.addItem(d["name"], d["deck_id"])
        self.deck_cb.addItem("ohne Deck", self.NO_DECK)
        self.deck_cb.setToolTip("Nur Wünsche zeigen (und exportieren), deren "
                                "Karte in diesem eigenen Deck steckt")
        self.deck_cb.currentIndexChanged.connect(lambda _i: self.reload())
        top.addWidget(self.deck_cb)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self._hover = attach_table_preview(self.table, 0)
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setItemDelegateForColumn(self.COL_QTY, _QuantityDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(self.COL_NOTES, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(self.COL_DECKS, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(self.COL_DECKS, 170)
        for col in (1, 2, 3):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, 80)
        self.table.cellDoubleClicked.connect(self._open_card)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, stretch=1)
        hint = QLabel("„Wunsch“ = so viele Kopien willst du insgesamt besitzen. "
                      "Doppelklick auf den Namen zeigt die Karte.")
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        add_btn = QPushButton("+ Karte…")
        add_btn.clicked.connect(self._add_card)
        self.remove_btn = QPushButton("Entfernen")
        self.remove_btn.clicked.connect(self._remove)
        self.clean_btn = QPushButton("Erfüllte entfernen")
        self.clean_btn.setToolTip("Karten entfernen, die du inzwischen oft genug besitzt")
        self.clean_btn.clicked.connect(self._remove_fulfilled)
        self.export_btn = QPushButton("Exportieren…")
        self.export_btn.clicked.connect(lambda: _export_list(
            self, "Wunschliste exportieren", "wunschliste.txt",
            lambda: ydb.export_wishlist_text(self.repo.db_path, **self._filter(),
                                             scope=self._scope()),
            lambda: ydb.export_wishlist_csv(self.repo.db_path, **self._filter())))
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        for b in (add_btn, self.remove_btn, self.clean_btn):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.export_btn)
        row.addWidget(close)
        lay.addLayout(row)
        self.reload()

    def _filter(self) -> dict:
        """list_wishlist-Parameter der Deck-Auswahl."""
        data = self.deck_cb.currentData()
        if data == self.NO_DECK:
            return {"without_deck": True}
        return {"deck_id": data}

    def _scope(self) -> str:
        data = self.deck_cb.currentData()
        if data is None:
            return ""
        return "ohne Deck" if data == self.NO_DECK else f"für {self.deck_cb.currentText()}"

    def reload(self, select: int | None = None) -> None:
        items = ydb.list_wishlist(self.repo.db_path, **self._filter())
        self.table.blockSignals(True)
        self.table.setRowCount(len(items))
        for r, w in enumerate(items):
            name = QTableWidgetItem(w["name"])
            name.setData(Qt.ItemDataRole.UserRole, w["card_id"])
            name.setToolTip(w["name_en"])
            name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
            qty = QTableWidgetItem()
            qty.setData(Qt.ItemDataRole.EditRole, int(w["quantity"]))
            qty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells = [name, qty]
            for value in (w["owned"], w["missing"] or "✓"):
                item = QTableWidgetItem(str(value))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                cells.append(item)
            decks = QTableWidgetItem(", ".join(f"{d} {n}x" for d, n in w["decks"]))
            decks.setFlags(decks.flags() & ~Qt.ItemFlag.ItemIsEditable)
            decks.setToolTip(decks.text() or "In keinem eigenen Deck")
            cells.append(decks)
            cells.append(QTableWidgetItem(w["notes"] or ""))
            for col, item in enumerate(cells):
                self.table.setItem(r, col, item)
            if w["card_id"] == select:
                self.table.setCurrentCell(r, 0)
        self.table.blockSignals(False)
        missing = sum(w["missing"] for w in items)
        open_ = sum(1 for w in items if w["missing"])
        scope = self._scope()
        if items:
            self.summary.setText(
                f"{len(items)} Karte(n) auf der Wunschliste"
                + (f" ({scope})" if scope else "")
                + f" · {open_} offen · {missing} Kopie(n) fehlen")
        elif scope:
            self.summary.setText(f"Keine Wünsche {scope}.")
        else:
            self.summary.setText(
                "Die Wunschliste ist leer. Karten kommen über „+ Karte…“, den "
                "☆-Knopf im Suche-Tab, „Fehlende Karten…“ eines Sets oder "
                "„Werkzeuge ▾ → Fehlende Karten auf die Wunschliste“ im "
                "Deck-Tab hinzu.")
        self.remove_btn.setEnabled(bool(items))
        self.clean_btn.setEnabled(len(items) > open_)
        self.export_btn.setEnabled(bool(items))

    def _card_at(self, row: int):
        item = self.table.item(row, 0) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _open_card(self, row: int, col: int) -> None:
        if col == 0 and self._card_at(row) is not None:
            navigation.open_card(self._card_at(row))

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        cid = self._card_at(item.row())
        if cid is None:
            return
        if item.column() == self.COL_QTY:
            try:
                value = int(item.data(Qt.ItemDataRole.EditRole))
            except (TypeError, ValueError):
                return
            ydb.set_wishlist_quantity(self.repo.db_path, cid, value)
            QTimer.singleShot(0, lambda: self.reload(cid))
        elif item.column() == self.COL_NOTES:
            ydb.set_wishlist_notes(self.repo.db_path, cid, item.text())

    def _add_card(self) -> None:
        dlg = CardSearchDialog(self.repo, self)
        dlg.setWindowTitle("Karte auf die Wunschliste")
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        cid = dlg.chosen_card_id() if accepted else None
        dlg.deleteLater()
        if cid is not None:
            ydb.add_to_wishlist(self.repo.db_path, cid, 1)
            self.reload(cid)

    def _remove(self) -> None:
        cid = self._card_at(self.table.currentRow())
        if cid is not None:
            ydb.remove_from_wishlist(self.repo.db_path, cid)
            self.reload()

    def _remove_fulfilled(self) -> None:
        n = ydb.remove_fulfilled_wishes(self.repo.db_path)
        self.reload()
        navigation.show_status(f"{n} erfüllte Wünsche entfernt")


class GiveAwayDialog(QDialog):
    """Kopien einer Karte abgeben (Tausch/Verkauf): je Druck eine Anzahl.
    Bei genau einem Druck ist der Ueberschuss vorbelegt. Mehr als den
    Ueberschuss abzugeben ist erlaubt (Hinweis, keine Sperre). 'amounts'
    = {entry_id: Anzahl} nach 'Abgeben'."""

    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        self.item = item
        self.amounts: dict[int, int] = {}
        self.setWindowTitle(f"Abgeben — {item['name']}")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            f"Im Bestand {item['owned']}, übrig {item['surplus']}. "
            "Wie viele Kopien gibst du ab (je Druck)?"))
        form = QFormLayout()
        self.spins: list[tuple[int, QSpinBox]] = []
        entries = item["entries"]
        for e in entries:
            sp = QSpinBox()
            sp.setRange(0, int(e["quantity"]))
            if len(entries) == 1:
                sp.setValue(min(item["surplus"], int(e["quantity"])))
            sp.valueChanged.connect(self._update)
            form.addRow(f"{ydb.print_label(e)} ({e['quantity']}×)", sp)
            self.spins.append((e["entry_id"], sp))
        lay.addLayout(form)
        self.note = QLabel()
        self.note.setObjectName("HintLabel")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = buttons.addButton("Abgeben", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update()

    def total(self) -> int:
        return sum(sp.value() for _e, sp in self.spins)

    def _update(self) -> None:
        n = self.total()
        self.ok_btn.setEnabled(n > 0)
        over = n - self.item["surplus"]
        self.note.setText(
            f"Abgeben: {n} Kopie(n)."
            + (f" Das sind {over} mehr als übrig — danach fehlen sie in "
               "Decks bzw. auf der Wunschliste." if over > 0 else ""))

    def _accept(self) -> None:
        self.amounts = {e: sp.value() for e, sp in self.spins if sp.value()}
        self.accept()


class SurplusDialog(QDialog):
    """Ueberschuss-/Tauschliste: Karten, von denen du mehr besitzt, als alle
    eigenen Decks zusammen, die Wunschliste und 'Immer behalten' verlangen.
    'Abgeben…' nimmt Kopien nach einem Tausch/Verkauf aus der Sammlung
    ('given' zaehlt die abgegebenen Kopien)."""

    COLUMNS = ["Karte", "Übrig", "Im Bestand", "Gebraucht für", "Drucke"]

    def __init__(self, repo: CardRepository, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.given = 0
        self.setWindowTitle("Überschuss / Tauschliste")
        self.resize(820, 540)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        top.addWidget(self.summary, stretch=1)
        top.addWidget(QLabel("Immer behalten:"))
        self.keep = QSpinBox()
        self.keep.setRange(0, 3)
        self.keep.setSuffix(" je Karte")
        self.keep.setToolTip("So viele Kopien jeder Karte zählen nie als Überschuss "
                             "(z. B. 3 = ein Playset behalten)")
        self.keep.valueChanged.connect(lambda _v: self.reload())
        top.addWidget(self.keep)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self._hover = attach_table_preview(self.table, 0)
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 60), (2, 90)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
        for col in (3, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(col, 180)
        self.table.cellDoubleClicked.connect(self._open_card)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        lay.addWidget(self.table, stretch=1)
        hint = QLabel("Gebraucht = alle eigenen Decks gleichzeitig (Referenz-Decks "
                      "zählen nicht), mindestens die Wunsch-Menge.")
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.give_btn = QPushButton("Abgeben…")
        self.give_btn.setToolTip("Getauschte oder verkaufte Kopien der markierten "
                                 "Karte aus der Sammlung nehmen")
        self.give_btn.clicked.connect(self.give_away)
        row.addWidget(self.give_btn)
        row.addStretch()
        self.export_btn = QPushButton("Exportieren…")
        self.export_btn.clicked.connect(lambda: _export_list(
            self, "Überschuss exportieren", "ueberschuss.txt",
            lambda: ydb.export_surplus_text(self.repo.db_path, self.keep.value()),
            lambda: ydb.export_surplus_csv(self.repo.db_path, self.keep.value())))
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        row.addWidget(self.export_btn)
        row.addWidget(close)
        lay.addLayout(row)
        self.reload()

    def reload(self) -> None:
        items = ydb.collection_surplus(self.repo.db_path, self.keep.value())
        self.items = items
        self.table.setRowCount(len(items))
        for r, s in enumerate(items):
            reason = [f"{d} {n}×" for d, n in s["decks"]]
            if s["wish"]:
                reason.append(f"Wunsch {s['wish']}×")
            cells = (s["name"], str(s["surplus"]), str(s["owned"]),
                     ", ".join(reason) or "—", s["prints"])
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col in (1, 2):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, s["card_id"])
                if col in (3, 4):
                    item.setToolTip(text)
                self.table.setItem(r, col, item)
        copies = sum(s["surplus"] for s in items)
        self.summary.setText(
            f"{len(items)} Karte(n) mit Überschuss · {copies} übrige Kopie(n)"
            if items else "Kein Überschuss — alles wird gebraucht.")
        self.export_btn.setEnabled(bool(items))
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.give_btn.setEnabled(self._current() is not None)

    def _current(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or not self.table.selectedIndexes():
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        cid = item.data(Qt.ItemDataRole.UserRole)
        return next((s for s in self.items if s["card_id"] == cid), None)

    def give_away(self) -> int:
        """Markierte Karte: Kopien je Druck abgeben. Rueckgabe: Anzahl."""
        item = self._current()
        if item is None:
            return 0
        dlg = GiveAwayDialog(item, self)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        amounts = dlg.amounts if accepted else {}
        dlg.deleteLater()
        if not amounts:
            return 0
        n = ydb.remove_collection_copies(self.repo.db_path, amounts)
        self.given += n
        self.reload()
        navigation.show_status(f"{n}× {item['name']} aus der Sammlung genommen")
        return n

    def _open_card(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item is not None:
            navigation.open_card(item.data(Qt.ItemDataRole.UserRole))


_IMPORT_FIELD_DE = {
    "quantity": "Anzahl", "passcode": "Passcode", "name": "Name",
    "name_en": "Name (EN)", "set_code": "Set", "language": "Sprache",
    "rarity": "Seltenheit", "edition": "Edition", "condition": "Zustand",
    "notes": "Notizen", "prints": "Drucke",
}


class CollectionImportDialog(QDialog):
    """Vorschau eines CSV-Imports: was erkannt wurde, welche Zeilen keiner
    Karte zugeordnet werden konnten, und die Wahl Hinzufuegen / Ersetzen.
    'replace' sagt dem Aufrufer, welcher Modus gewaehlt wurde."""

    def __init__(self, report: dict, path: str, parent=None):
        super().__init__(parent)
        self.report = report
        self.replace = False
        self.setWindowTitle("Sammlung importieren")
        self.resize(640, 460)
        lay = QVBoxLayout(self)
        columns = ", ".join(_IMPORT_FIELD_DE.get(c, c) for c in report["columns"])
        summary = QLabel(
            f"<b>{html.escape(os.path.basename(path))}</b><br>"
            f"Erkannt: {report['cards']} Karten · {report['copies']} Exemplare "
            f"in {len(report['prints'])} Druck(en)<br>"
            f"Spalten: {html.escape(columns)}")
        summary.setWordWrap(True)
        lay.addWidget(summary)
        problems = ([f"Zeile {n}: keine Karte gefunden — {t}" for n, t in report["unknown"]]
                    + [f"Zeile {n}: ungültige Anzahl — {t}" for n, t in report["invalid"]])
        self.problems = problems
        if problems:
            lay.addWidget(QLabel(f"{len(problems)} Zeile(n) werden übersprungen:"))
            lst = QListWidget()
            lst.addItems(problems)
            lay.addWidget(lst, stretch=1)
        else:
            lay.addStretch(1)
        self.add_radio = QRadioButton(
            "Zur Sammlung hinzufügen (gleiche Drucke werden zusammengezählt)")
        self.replace_radio = QRadioButton(
            "Sammlung ersetzen (die jetzige Datenbank wird vorher gesichert)")
        self.add_radio.setChecked(True)
        lay.addWidget(self.add_radio)
        lay.addWidget(self.replace_radio)
        row = QHBoxLayout()
        row.addStretch()
        self.ok_btn = QPushButton("Importieren")
        self.ok_btn.setEnabled(bool(report["prints"]))
        self.ok_btn.clicked.connect(self._accept)
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.reject)
        row.addWidget(self.ok_btn)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _accept(self) -> None:
        self.replace = self.replace_radio.isChecked()
        self.accept()


class CollectionView(QWidget):
    COLUMNS = ["Name", "Menge", "Drucke"]
    COL_QTY, COL_PRINTS = 1, 2

    def __init__(self, repo: CardRepository):
        super().__init__()
        self.repo = repo
        self._wishes: dict[int, int] = {}     # card_id -> Wunsch (★-Markierung)

        layout = QVBoxLayout(self)

        toolbar = QHBoxLayout()
        self.summary = QLabel("")
        # Umbrechen statt die Mindestbreite des Fensters zu bestimmen.
        self.summary.setWordWrap(True)
        refresh_btn = QPushButton("Aktualisieren")
        refresh_btn.clicked.connect(self.refresh)
        export_btn = QPushButton("Exportieren…")
        export_btn.clicked.connect(self._export)
        self.reset_btn = QPushButton("Zurücksetzen")
        self.reset_btn.setToolTip("Alle Filter der Sammlung leeren")
        self.reset_btn.clicked.connect(self.reset_filters)
        import_btn = QPushButton("Importieren…")
        import_btn.setToolTip("Sammlung aus einer CSV-Datei einlesen "
                              "(z. B. dem eigenen CSV-Export)")
        import_btn.clicked.connect(self._import)
        self.lists_btn = menu_button("Listen ▾", [
            ("Sets…", self.open_set_overview,
             "Sammlung je Set: wie viele Karten eines Sets du besitzt, was fehlt"),
            ("Wunschliste…", self.open_wishlist,
             "Karten, die du haben willst — fließen in die Einkaufsliste ein"),
            ("Überschuss / Tausch…", self.open_surplus,
             "Karten, von denen du mehr hast, als Decks und Wunschliste brauchen"),
        ])
        # Eine Aktionsquelle fuer Knopf und Rechtsklick-Menue der Tabelle.
        self.remove_action = QAction("Karte entfernen", self)
        self.remove_action.setToolTip("Markierte Karte mit allen Drucken aus "
                                      "der Sammlung entfernen (Entf)")
        self.remove_action.triggered.connect(self._remove_selected)
        self.remove_btn = action_button(self.remove_action)
        toolbar.addWidget(self.summary, stretch=1)
        toolbar.addWidget(self.reset_btn)
        toolbar.addWidget(self.lists_btn)
        toolbar.addWidget(import_btn)
        toolbar.addWidget(export_btn)
        toolbar.addWidget(refresh_btn)
        toolbar.addWidget(self.remove_btn)

        # Filterleiste: Namenssuche + Dropdowns. Die Dropdowns zeigen nur
        # Werte, die im Bestand tatsaechlich vorkommen.
        filters = QHBoxLayout()
        self.filter_text = QLineEdit()
        self.filter_text.setPlaceholderText("Name, Set-Nr. oder Passcode …")
        self.filter_text.setMinimumWidth(160)
        self.filter_text.setToolTip(
            "Findet Kartennamen (deutsch/englisch), Passcodes, Set-Nummern "
            "(RA01-DE008) und Set-Kürzel (RA01 oder LOB-).")
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(250)
        self._filter_timer.timeout.connect(self._apply_filters)
        self.filter_text.textChanged.connect(self._filter_timer.start)
        self.filter_cat = QComboBox()
        self.filter_attr = QComboBox()
        self.filter_arch = QComboBox()
        for cb in (self.filter_cat, self.filter_attr, self.filter_arch):
            cb.addItem("(alle)", None)
            cb.currentIndexChanged.connect(self._apply_filters)
        # Archetyp-/Attribut-Listen nicht auf den laengsten Eintrag
        # aufziehen (die Filterzeile bestimmt die Mindestbreite des Fensters
        # mit); die aufgeklappte Liste zeigt die vollen Namen.
        for cb, chars in ((self.filter_cat, 10), (self.filter_attr, 8),
                          (self.filter_arch, 12)):
            cb.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(chars)
        self.filter_cat.addItem("Monster (alle)", "monster")
        for cat in COLLECTION_CLASS_ORDER:
            self.filter_cat.addItem(COLLECTION_CLASS_DE[cat], cat)
        self.filter_in_text = QCheckBox("auch Kartentext")
        self.filter_in_text.setToolTip("Den Suchtext auch im Effekttext suchen")
        self.filter_in_text.toggled.connect(self._apply_filters)
        filters.addWidget(self.filter_text, stretch=1)
        filters.addWidget(self.filter_in_text)
        filters.addWidget(QLabel("Klasse:"))
        filters.addWidget(self.filter_cat)
        filters.addWidget(QLabel("Attribut:"))
        filters.addWidget(self.filter_attr)
        filters.addWidget(QLabel("Archetyp:"))
        filters.addWidget(self.filter_arch)
        self.filter_untranslated = QCheckBox("Nur unübersetzte")
        self.filter_untranslated.setToolTip(
            "Nur Karten ohne deutsche Übersetzung zeigen (Anzeige fällt dort "
            "auf den englischen Namen zurück)."
        )
        self.filter_untranslated.toggled.connect(self._apply_filters)
        filters.addWidget(self.filter_untranslated)
        # Verwendung: ohne eigenes Label (Mindestbreite), der erste Eintrag
        # beschriftet die Auswahl.
        self.filter_use = QComboBox()
        self.filter_use.addItem("Verwendung: alle", None)
        for key, label in ydb.COLLECTION_USAGE:
            self.filter_use.addItem(label, key)
        self.filter_use.setToolTip(
            "„frei verfügbar“: mehr Kopien, als deine eigenen Decks und die "
            "Wunschliste brauchen (wie „Überschuss / Tausch“) · "
            "„in eigenen Decks“: steckt in mindestens einem eigenen Deck · "
            "„auf der Wunschliste“: mit ★ markiert")
        self.filter_use.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.filter_use.setMinimumContentsLength(10)
        self.filter_use.currentIndexChanged.connect(self._apply_filters)
        # In der oberen Zeile (die Zusammenfassung bricht dort um); in der
        # Filterzeile wuerde sie die Mindestbreite des Fensters erhoehen.
        toolbar.insertWidget(1, self.filter_use)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        # Nur die Menge ist editierbar (per Doppelklick/F2, Editor on demand)
        # -- und nur bei Karten mit genau einem Druck; sonst und ueber die
        # Spalte 'Drucke' oeffnet ein Doppelklick den Drucke-Dialog.
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.setItemDelegateForColumn(self.COL_QTY, _QuantityDelegate(self.table))
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.verticalHeader().setVisible(False)
        # Entf entfernt die gewaehlte Karte (mit Rueckfrage). Nur mit Fokus
        # auf der Tabelle selbst -- nicht, waehrend die Menge editiert wird.
        self.delete_shortcut = QShortcut(
            QKeySequence(QKeySequence.StandardKey.Delete), self.table)
        self.delete_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.delete_shortcut.activated.connect(self._remove_selected)
        # Kompakte Zeilen; der Name bekommt den Platz, "Drucke" nur so viel,
        # wie die laengste Aufschluesselung braucht (_fit_prints_column).
        self._fit_row_height()
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft
                                   | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(self.COL_QTY, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(self.COL_PRINTS, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(self.COL_QTY, 70)

        layout.addLayout(toolbar)
        layout.addLayout(filters)
        layout.addWidget(self.table)
        # Schwebende Kartenbild-Vorschau beim Ueberfahren einer Zeile.
        self._hover = HoverCardPreview(self.table, self._hover_card_id)
        # Doppelklick auf eine Karte -> read-only Detail-Pop-up (lazy angelegt,
        # je View wiederverwendet).
        self._detail_dialog: CardDetailDialog | None = None
        self.table.cellDoubleClicked.connect(self._open_detail)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_context_menu)
        self.refresh()

    def context_menu_at(self, pos) -> QMenu | None:
        """Rechtsklick an 'pos' (Viewport): Zeile waehlen, Menue bauen --
        Details, Drucke, Wunschliste und dieselbe Entfernen-Aktion wie der
        Knopf. None auf Kopfzeilen/Leerraum."""
        row = self.table.rowAt(pos.y())
        card_id = self._card_id_at(row)
        if card_id is None:
            return None
        self.table.setCurrentCell(row, 0)
        menu = QMenu(self.table)
        menu.setToolTipsVisible(True)
        details = menu.addAction("Details…")
        details.triggered.connect(lambda: self._open_detail(row, 0))
        prints = menu.addAction("Drucke bearbeiten…")
        prints.setToolTip("Set, Sprache, Seltenheit, Edition, Zustand je Druck")
        prints.triggered.connect(lambda: self.open_prints(card_id))
        wished = card_id in self._wishes
        wish = menu.addAction("Von der Wunschliste nehmen" if wished
                              else "Auf die Wunschliste ☆")
        wish.triggered.connect(lambda: self._toggle_wish(card_id, wished))
        menu.addSeparator()
        menu.addAction(self.remove_action)
        return menu

    def _on_context_menu(self, pos) -> None:
        menu = self.context_menu_at(pos)
        if menu is not None:
            menu.exec(self.table.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def palette_commands(self) -> list[tuple]:
        """Befehle fuer die Befehlspalette (Strg+K) ausserhalb der Menues."""
        return [
            ("Sammlung importieren…", self._import, "CSV einlesen"),
            ("Sammlung exportieren…", self._export, ".txt, .pdf, .md oder .csv"),
            ("Sammlungsfilter zurücksetzen", self.reset_filters, ""),
        ]

    def _toggle_wish(self, card_id: int, wished: bool) -> None:
        """Wunsch setzen oder entfernen -- wie der ☆-Knopf im Suche-Tab
        (Ziel-Menge 1; anpassen in „Listen ▾ → Wunschliste…“)."""
        if wished:
            ydb.remove_from_wishlist(self.repo.db_path, card_id)
            navigation.show_status("Von der Wunschliste genommen.")
        else:
            ydb.add_to_wishlist(self.repo.db_path, card_id, 1)
            navigation.show_status("Auf die Wunschliste gesetzt (★).")
        self._reload_selecting(card_id)

    def _hover_card_id(self, pos):
        """card_id, wenn 'pos' (Viewport-Koord.) auf dem Namenstext einer
        Datenzeile liegt; None bei Gruppen-Kopfzeilen, anderen Spalten und
        Leerraum -- speist die Hover-Bildvorschau."""
        row = self.table.rowAt(pos.y())
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None or not pos_over_item_text(self.table, item, pos):
            return None
        return item.data(COLLECTION_CARD_ID)

    def _open_detail(self, row: int, col: int) -> None:
        """Doppelklick: Name -> Karten-Pop-up; Drucke (oder Menge bei
        mehreren Drucken) -> Drucke-Dialog. Bei genau einem Druck oeffnet die
        Mengen-Zelle stattdessen den Spinbox-Editor. Kopfzeilen ignorieren."""
        card_id = self._card_id_at(row)
        if card_id is None:
            return
        if col == self.COL_PRINTS or (col == self.COL_QTY and self._single_entry(row) is None):
            self.open_prints(card_id)
            return
        if col == self.COL_QTY:
            return
        if self._detail_dialog is None:
            self._detail_dialog = CardDetailDialog(self.repo, self)
            self._detail_dialog.translation_changed.connect(self.refresh)
        self._detail_dialog.load(card_id)
        self._detail_dialog.show()
        self._detail_dialog.raise_()
        self._detail_dialog.activateWindow()

    def open_prints(self, card_id: int) -> None:
        """Drucke-Dialog einer Karte; danach Sammlung neu laden."""
        dlg = CollectionPrintsDialog(self.repo, card_id, self)
        dlg.exec()
        changed = dlg.changed
        dlg.deleteLater()
        if changed:
            self._reload_selecting(card_id)

    def _reload_filter_values(self) -> None:
        """Attribut-/Archetyp-Dropdowns aus dem Bestand neu befuellen;
        die aktuelle Auswahl bleibt erhalten."""
        for cb, column, trans in (
            (self.filter_attr, "attribute", ATTR_DE),
            (self.filter_arch, "archetype", {}),
        ):
            keep = cb.currentData()
            cb.blockSignals(True)
            cb.clear()
            cb.addItem("(alle)", None)
            for val in ydb.collection_distinct(self.repo.db_path, column):
                cb.addItem(trans.get(val, val), val)
            idx = cb.findData(keep)
            cb.setCurrentIndex(max(idx, 0))
            cb.blockSignals(False)

    def refresh(self) -> None:
        """Voller Refresh: Filter-Dropdowns neu laden + Daten aktualisieren.
        Wird nach Sammlung-Mutationen (Hinzufuegen/Entfernen) aufgerufen."""
        if not self.repo.exists():
            self.table.clearSpans()
            self.table.setRowCount(0)
            self.summary.setText("Keine Datenbank vorhanden.")
            return
        self._reload_filter_values()
        self._apply_filters()

    def _fit_row_height(self) -> None:
        self.table.verticalHeader().setDefaultSectionSize(
            self.fontMetrics().height() + 10)

    def changeEvent(self, event) -> None:
        # Ansicht -> Schriftgroesse: Zeilenhoehe mitziehen.
        if event.type() == QEvent.Type.FontChange:
            self._fit_row_height()
        super().changeEvent(event)

    def focus_search(self) -> None:
        """Strg+F: ins Filterfeld der Sammlung springen."""
        self.filter_text.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.filter_text.selectAll()

    def _apply_filters(self) -> None:
        """Nur Daten neu laden und Tabelle befuellen -- ohne Filter-Dropdowns
        neu abzufragen. Wird bei jeder Filter-Aenderung aufgerufen."""
        if not self.repo.exists():
            return
        cards = ydb.list_collection_cards(
            self.repo.db_path,
            text=self.filter_text.text(),
            category=self.filter_cat.currentData(),
            attribute=self.filter_attr.currentData(),
            archetype=self.filter_arch.currentData(),
            untranslated_only=self.filter_untranslated.isChecked(),
            in_text=self.filter_in_text.isChecked(),
            usage=self.filter_use.currentData(),
        )
        # Auswahl + Scrollposition ueber den Neuaufbau retten (z.B. nach
        # einer DE-Uebersetzung im Detail-Pop-up).
        keep_card = self._card_id_at(self.table.currentRow())
        keep_scroll = self.table.verticalScrollBar().value()
        # Nach Klasse bucketn (Monster getrennt nach Main-/Extra-Deck);
        # Reihenfolge je Gruppe bleibt alphabetisch (aus der Datenschicht).
        buckets: dict[str, list] = {c: [] for c in COLLECTION_CLASS_ORDER}
        for card in cards:
            buckets[card["cls"]].append(card)
        self._wishes = ydb.wishlist_card_ids(self.repo.db_path)
        self.table.setUpdatesEnabled(False)
        # Befuellen ohne itemChanged-Signale -- sonst feuert jede Mengen-Zelle
        # beim Aufbau und schriebe in die DB zurueck.
        self.table.blockSignals(True)
        self.table.clearSpans()
        self.table.setRowCount(0)
        try:
            for cat in COLLECTION_CLASS_ORDER:
                group = buckets[cat]
                if not group:
                    continue
                self._add_header_row(
                    COLLECTION_CLASS_DE[cat], sum(card["quantity"] for card in group)
                )
                for card in group:
                    self._add_data_row(card)
        finally:
            self.table.blockSignals(False)
            self.table.setUpdatesEnabled(True)
        self._fit_prints_column()
        if keep_card is not None:
            self._select_card(keep_card)
        self.table.verticalScrollBar().setValue(keep_scroll)
        self._update_summary()

    def _fit_prints_column(self) -> None:
        """Spalte "Drucke" einmal nach dem Befuellen auf ihren laengsten
        Eintrag setzen (gedeckelt). Bewusst kein ResizeToContents: das misst
        bei sichtbarer Tabelle nach jedem setItem neu (Einfrieren, s. 0.9.3)."""
        fm = self.table.fontMetrics()
        widest = fm.horizontalAdvance(self.COLUMNS[self.COL_PRINTS])
        for r in range(self.table.rowCount()):
            item = self.table.item(r, self.COL_PRINTS)
            if item is not None and item.text():
                widest = max(widest, fm.horizontalAdvance(item.text()))
        cap = max(160, self.table.viewport().width() // 2)
        self.table.setColumnWidth(self.COL_PRINTS, min(widest + 28, cap))

    def _card_id_at(self, row: int):
        """card_id der Tabellenzeile oder None (Kopfzeile/keine Zeile)."""
        item = self.table.item(row, 0) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _single_entry(self, row: int):
        """entry_id, wenn die Karte genau einen Druck hat (Menge direkt
        editierbar), sonst None."""
        item = self.table.item(row, self.COL_QTY) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _select_card(self, card_id: int) -> None:
        for r in range(self.table.rowCount()):
            if self._card_id_at(r) == card_id:
                self.table.setCurrentCell(r, 0)
                break

    def _reload_selecting(self, card_id: int) -> None:
        self._apply_filters()
        self._select_card(card_id)

    def _refresh_group_headers(self) -> None:
        """Kopfzeilen-Zaehler aus den Mengen-Zellen neu summieren (nach
        einer Mengenaenderung, ohne die Tabelle neu aufzubauen)."""
        header, count = None, 0

        def flush():
            if header is not None:
                label = header.text().rsplit("  (", 1)[0]
                header.setText(f"{label}  ({count})")

        self.table.blockSignals(True)
        try:
            for r in range(self.table.rowCount()):
                if self._card_id_at(r) is None:
                    flush()
                    header, count = self.table.item(r, 0), 0
                else:
                    qty = self.table.item(r, self.COL_QTY)
                    count += int(qty.data(Qt.ItemDataRole.EditRole) or 0)
            flush()
        finally:
            self.table.blockSignals(False)

    def _add_header_row(self, label: str, count: int) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        item = QTableWidgetItem(f"{label}  ({count})")
        # Kopfzeile: nur aktiviert (nicht auswählbar/editierbar), keine card_id.
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = item.font(); font.setBold(True); item.setFont(font)
        item.setBackground(GROUP_HEADER_BG)
        item.setForeground(GROUP_HEADER_FG)
        self.table.setItem(r, 0, item)
        self.table.setSpan(r, 0, 1, len(self.COLUMNS))

    def _add_data_row(self, card: dict) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        wish = self._wishes.get(card["card_id"], 0)
        name_item = QTableWidgetItem((card["name_de"] or card["name"])
                                     + ("  ★" if wish else ""))
        # card_id an der Namenszelle -- identifiziert die Zeile (eine Karte =
        # eine Zeile) und speist die Hover-Bildvorschau.
        name_item.setData(Qt.ItemDataRole.UserRole, card["card_id"])
        name_item.setData(COLLECTION_CARD_ID, card["card_id"])
        name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        # Karten ohne deutsche Uebersetzung sichtbar markieren -- der Name oben
        # ist dann der englische Fallback.
        if not card["name_de"]:
            name_item.setForeground(UNTRANSLATED_FG)
            name_item.setToolTip(
                "Noch keine deutsche Übersetzung — angezeigt wird der "
                "englische Name als Fallback. Übersetzung über den "
                "DE-Button im Detailbereich des Suche-Tabs ergänzbar."
            )
        if wish:
            tip = name_item.toolTip()
            name_item.setToolTip((tip + "\n\n" if tip else "")
                                 + f"★ Auf der Wunschliste (Ziel: {wish} Kopien)")
        self.table.setItem(r, 0, name_item)

        # Gesamtmenge; bei genau einem Druck direkt editierbar (Spinbox-
        # Delegate, entry_id in UserRole), sonst schreibgeschuetzt.
        prints = card["prints"]
        qty_item = QTableWidgetItem()
        qty_item.setData(Qt.ItemDataRole.EditRole, int(card["quantity"]))
        qty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if len(prints) == 1:
            qty_item.setData(Qt.ItemDataRole.UserRole, prints[0]["entry_id"])
        else:
            qty_item.setFlags(qty_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            qty_item.setToolTip("Mehrere Drucke — Doppelklick öffnet die Drucke")
        self.table.setItem(r, self.COL_QTY, qty_item)

        prints_item = QTableWidgetItem(ydb.prints_summary(prints))
        prints_item.setFlags(prints_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        prints_item.setToolTip("Doppelklick: Drucke (Set, Sprache, Menge) bearbeiten")
        self.table.setItem(r, self.COL_PRINTS, prints_item)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        """Mengenaenderung einer Karte mit genau einem Druck in die DB
        schreiben. Waehrend des Tabellenaufbaus sind Signale geblockt."""
        if item.column() != self.COL_QTY:
            return
        entry_id = self._single_entry(item.row())
        card_id = self._card_id_at(item.row())
        if entry_id is None or card_id is None:
            return
        try:
            value = int(item.data(Qt.ItemDataRole.EditRole))
        except (TypeError, ValueError):
            return
        if value < 1:
            return
        ydb.set_collection_quantity(self.repo.db_path, entry_id, value)
        # Aufschluesselung ('2× RA01-DE008') nennt die Menge mit.
        entry = ydb.list_collection(self.repo.db_path, card_id=card_id)
        self.table.blockSignals(True)
        self.table.item(item.row(), self.COL_PRINTS).setText(
            ydb.prints_summary(entry))
        self.table.blockSignals(False)
        self._refresh_group_headers()
        self._update_summary()

    def _remove_selected(self) -> None:
        row = self.table.currentRow()
        card_id = self._card_id_at(row)
        if card_id is None:
            return  # Gruppen-Kopfzeile, keine Karte
        name = self.table.item(row, 0).text()
        qty = self.table.item(row, self.COL_QTY).data(Qt.ItemDataRole.EditRole)
        reply = QMessageBox.question(
            self, "Karte entfernen",
            f"'{name}' mit allen Drucken ({qty} Exemplar(e)) aus der Sammlung "
            "entfernen?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            ydb.remove_collection_card(self.repo.db_path, card_id)
            self.refresh()

    def _filters_active(self) -> bool:
        return bool(
            self.filter_text.text().strip()
            or self.filter_cat.currentData()
            or self.filter_attr.currentData()
            or self.filter_arch.currentData()
            or self.filter_untranslated.isChecked()
            or self.filter_use.currentData()
        )

    def reset_filters(self) -> None:
        """Alle Filter leeren -- Signale geblockt, danach genau ein Neuaufbau."""
        widgets = (self.filter_text, self.filter_cat, self.filter_attr,
                   self.filter_arch, self.filter_untranslated, self.filter_in_text,
                   self.filter_use)
        for w in widgets:
            w.blockSignals(True)
        try:
            self._filter_timer.stop()
            self.filter_text.clear()
            for cb in (self.filter_cat, self.filter_attr, self.filter_arch,
                       self.filter_use):
                cb.setCurrentIndex(0)
            self.filter_untranslated.setChecked(False)
            self.filter_in_text.setChecked(False)
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._apply_filters()

    def show_set(self, prefix: str) -> None:
        """Sammlung auf ein Set eingrenzen (aus der Set-Uebersicht)."""
        self.reset_filters()
        self._filter_timer.stop()
        self.filter_text.blockSignals(True)
        self.filter_text.setText(f"{prefix}-")
        self.filter_text.blockSignals(False)
        self._apply_filters()

    def open_set_overview(self) -> None:
        """Dialog 'Sammlung je Set'; Doppelklick auf ein Set filtert danach."""
        if not self.repo.exists():
            return
        dlg = SetOverviewDialog(self.repo, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.chosen:
            self.show_set(dlg.chosen)
        dlg.deleteLater()

    def open_wishlist(self) -> None:
        if not self.repo.exists():
            return
        dlg = WishlistDialog(self.repo, self)
        dlg.exec()
        dlg.deleteLater()
        self._apply_filters()            # ★-Markierungen nachziehen

    def open_surplus(self) -> None:
        if not self.repo.exists():
            return
        dlg = SurplusDialog(self.repo, self)
        dlg.exec()
        given = dlg.given
        dlg.deleteLater()
        if given:
            self.refresh()               # Bestand geaendert

    def _export(self) -> None:
        """Sammlung exportieren -- als .txt/.pdf, Markdown (.md) oder CSV fuer
        Excel (.csv), immer ohne Effekttexte (die gibt es nur im Deck-Export).
        Beruecksichtigt die aktiven Filter; ohne Filter ist es die gesamte
        Sammlung."""
        if not self.repo.exists():
            QMessageBox.warning(
                self, "Export nicht möglich", "Keine Datenbank vorhanden."
            )
            return
        suggested = "sammlung-gefiltert" if self._filters_active() else "sammlung"
        path, selected = QFileDialog.getSaveFileName(
            self, "Sammlung exportieren", suggested + ".txt",
            "Textdatei (*.txt);;PDF-Datei (*.pdf);;Markdown (*.md);;"
            "CSV für Excel (*.csv)",
        )
        if not path:
            return
        path, ext = resolve_export_path(
            path, selected,
            {"Text": ".txt", "PDF": ".pdf", "Markdown": ".md", "CSV": ".csv"},
            default_ext=".txt",
        )
        kwargs = dict(
            text=self.filter_text.text(),
            category=self.filter_cat.currentData(),
            attribute=self.filter_attr.currentData(),
            archetype=self.filter_arch.currentData(),
            untranslated_only=self.filter_untranslated.isChecked(),
            in_text=self.filter_in_text.isChecked(),
            usage=self.filter_use.currentData(),
        )
        try:
            if ext == ".md":
                write_text_file(
                    path, ydb.export_collection_markdown(self.repo.db_path, **kwargs)
                )
            elif ext == ".csv":
                write_csv_file(
                    path, ydb.export_collection_csv(self.repo.db_path, **kwargs)
                )
            else:
                text = ydb.export_collection_text(self.repo.db_path, **kwargs)
                if ext == ".pdf":
                    write_text_pdf(path, text)
                else:
                    write_text_file(path, text)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export fehlgeschlagen", str(exc))
            return
        self.summary.setText(f"Sammlung exportiert nach {path}")
        navigation.show_status(f"Sammlung exportiert nach {path}")

    def _import(self) -> None:
        """CSV auswaehlen, Vorschau zeigen, dann hinzufuegen oder ersetzen."""
        if not self.repo.exists():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Sammlung importieren", "",
            "CSV-Datei (*.csv *.txt);;Alle Dateien (*)")
        if path:
            self.import_csv(path)

    def import_csv(self, path: str) -> None:
        try:
            report = ydb.parse_collection_csv(
                self.repo.db_path, ydb.read_collection_csv(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import nicht möglich", str(exc))
            return
        dlg = CollectionImportDialog(report, path, self)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        replace = dlg.replace
        dlg.deleteLater()
        if not accepted:
            return
        try:
            if replace:
                ydb.create_backup(self.repo.db_path,
                                  self.repo.db_path + IMPORT_BACKUP_SUFFIX)
            copies = ydb.import_collection_rows(
                self.repo.db_path, report["prints"], replace=replace)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import fehlgeschlagen", str(exc))
            return
        self.refresh()
        mode = "ersetzt" if replace else "ergänzt"
        msg = f"Sammlung {mode}: {report['cards']} Karten, {copies} Exemplare importiert"
        skipped = len(report["unknown"]) + len(report["invalid"])
        if skipped:
            msg += f", {skipped} Zeile(n) übersprungen"
        navigation.show_status(msg)
        self.last_import_message = msg

    def _update_summary(self) -> None:
        entries, unique, total, untranslated = ydb.collection_summary_stats(
            self.repo.db_path
        )
        text = (
            f"{unique} verschiedene Karten  ·  {total} Karten gesamt  ·  "
            f"{entries} Drucke"
        )
        if untranslated:
            text += f"  ·  {untranslated} ohne deutsche Übersetzung"
        if self._filters_active():
            # Aus der Tabelle gezaehlt -- bleibt nach Mengenaenderungen aktuell.
            cards_shown, shown = 0, 0
            for r in range(self.table.rowCount()):
                if self._card_id_at(r) is not None:
                    cards_shown += 1
                    qty = self.table.item(r, self.COL_QTY)
                    shown += int(qty.data(Qt.ItemDataRole.EditRole) or 0)
            text += f"  ·  Filter: {cards_shown} Karten ({shown} Exemplare)"
        self.summary.setText(text)
