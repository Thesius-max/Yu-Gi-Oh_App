"""Dialoge des Deck-Tabs: Kombo-aus-Deck, Referenz-Korpus, Listen-Diff,
Einkaufsliste, Side-Plan, Starthand-Statistik.

ComboFromDeckDialog (Bausteine aus Deck-Karten ankreuzen),
ReferenceDeckDialog (Meta-Listen als .ydk in den Korpus importieren;
binden keinen Bestand), DeckCorpusDiffDialog (kopiengenauer
Vergleich Main+Extra gegen eine Referenz-Liste) und ShoppingListDialog
(fehlende Karten ueber alle eigenen Decks, mit Export), SidePlanDialog
(je Matchup Karten rein/raus mit Live-Pruefung) und StarthandStatsDialog
(Monte-Carlo-Statistik der Startbarkeit je Kombo-Linie).

Werkzeug-Dialoge: SmallWorldDialog (Brueckenkarten Hand -> Bruecke ->
Ziel), DeckStatsDialog (Zusammensetzung als Balken) und DrawCalcDialog
(allgemeiner Aufdecken-/Verbannen-Rechner, mit dem Deck vorbelegt).
"""

from __future__ import annotations

import datetime
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem,
    QTextBrowser, QVBoxLayout, QWidget
)

import yugioh_db as ydb

from . import navigation
from .carddetail import CardDetailDialog, CardSearchDialog
from .exporting import (
    resolve_export_path, write_csv_file, write_text_file, write_text_pdf
)
from .labels import (
    ATTR_DE, CATEGORY_DE, CATEGORY_ORDER, RACE_DE, SPELL_KIND_DE,
    TRAP_KIND_DE, ZONE_LABELS, import_report_lines, monster_stats_text, often,
    pct, small_world_match_text,
)
from .repository import CardRepository
from .widgets import (
    BarChart, EmptyHintList, section_label, set_section_text, with_help,
)


class ComboFromDeckDialog(QDialog):
    """Neue Kombo direkt aus den Karten des aktiven Decks: Name vergeben,
    Bausteine ankreuzen (Main + Extra — das Side Deck zählt bei der
    Kombo-Abdeckung ohnehin nicht mit)."""

    def __init__(self, repo: CardRepository, deck_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kombo aus Deck anlegen")
        self.resize(420, 520)
        v = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("z.B. 'Karte X → Endboard Y'")
        form.addRow("Name", self.name_edit)
        v.addLayout(form)
        v.addWidget(section_label("Bausteine ankreuzen"))
        self.list = QListWidget()
        for zone in ("main", "extra"):
            rows = ydb.deck_cards(repo.db_path, deck_id, zone)
            if not rows:
                continue
            header = QListWidgetItem(f"— {ZONE_LABELS[zone]} —")
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            font = header.font(); font.setBold(True); header.setFont(font)
            self.list.addItem(header)
            for r in rows:
                item = QListWidgetItem(r["name"])
                item.setData(Qt.ItemDataRole.UserRole, r["card_id"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.list.addItem(item)
        v.addWidget(self.list, stretch=1)
        btn_row = QHBoxLayout()
        ok_btn = QPushButton("Anlegen")
        ok_btn.clicked.connect(self._accept)
        cancel_btn = QPushButton("Abbrechen")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addStretch()
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        v.addLayout(btn_row)

    def _accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.information(self, "Kombo", "Bitte einen Namen vergeben.")
            return
        self.accept()

    def combo_name(self) -> str:
        return self.name_edit.text().strip()

    def selected_card_ids(self) -> list[int]:
        return [
            self.list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        ]


class _ReferenceMetaDialog(QDialog):
    """Kleines Formular fuer die Korpus-Tags eines Referenz-Decks:
    Name, Quelle (Turnier/URL/Spieler) und Stand der Liste."""

    def __init__(self, default_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Referenz-Deck importieren")
        form = QFormLayout(self)
        self.name_edit = QLineEdit(default_name)
        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("Turnier, URL oder Spieler")
        self.date_edit = QLineEdit(datetime.date.today().isoformat())
        self.date_edit.setPlaceholderText("JJJJ-MM-TT (leer = unbekannt)")
        form.addRow("Name:", self.name_edit)
        form.addRow("Quelle:", self.source_edit)
        form.addRow("Stand:", self.date_edit)
        btns = QHBoxLayout()
        ok_btn = QPushButton("Importieren")
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self._accept_checked)
        cancel_btn = QPushButton("Abbrechen")
        cancel_btn.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(ok_btn)
        btns.addWidget(cancel_btn)
        form.addRow(btns)

    def _accept_checked(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Eingabe fehlt", "Name darf nicht leer sein.")
            return
        date = self.date_edit.text().strip()
        if date:
            try:
                datetime.date.fromisoformat(date)
            except ValueError:
                QMessageBox.warning(
                    self, "Ungültiges Datum",
                    "Stand bitte als JJJJ-MM-TT angeben (oder leer lassen).",
                )
                return
        self.accept()

    def values(self) -> tuple[str, str | None, str | None]:
        return (
            self.name_edit.text().strip(),
            self.source_edit.text().strip() or None,
            self.date_edit.text().strip() or None,
        )


class ReferenceDeckDialog(QDialog):
    """Korpus-Verwaltung: importierte Meta-Decklisten (Referenz-Decks).
    Sie liefern Co-Occurrence-Daten fuer die Kartenvorschlaege, binden
    keinen Bestand und tauchen in keiner Deck-Auswahl auf."""

    def __init__(self, repo: CardRepository, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Referenz-Decks (Korpus)")
        self.resize(560, 420)
        self.repo = repo

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Meta-Decklisten als .ydk importieren (z.B. Turnier-Listen). "
            "Sie dienen nur als Datenbasis für Kartenvorschläge — neuere "
            "Listen zählen später mehr."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.listing = QListWidget()
        layout.addWidget(self.listing, stretch=1)

        btns = QHBoxLayout()
        import_btn = QPushButton("Importieren… (.ydk)")
        import_btn.clicked.connect(self._import)
        del_btn = QPushButton("Löschen")
        del_btn.clicked.connect(self._delete)
        close_btn = QPushButton("Schließen")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(import_btn)
        btns.addWidget(del_btn)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        layout.addLayout(btns)
        self._reload()

    def _reload(self) -> None:
        self.listing.clear()
        for d in ydb.list_reference_decks(self.repo.db_path):
            parts = [d["name"]]
            if d["format_date"]:
                parts.append(d["format_date"])
            if d["source"]:
                parts.append(d["source"])
            item = QListWidgetItem(" — ".join(parts) + f"  ({d['cards']} Karten)")
            item.setData(Qt.ItemDataRole.UserRole, d["deck_id"])
            self.listing.addItem(item)
        if self.listing.count() == 0:
            item = QListWidgetItem(
                "Noch keine Referenz-Decks — .ydk-Listen von Turnier-Seiten "
                "importieren."
            )
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.listing.addItem(item)

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Referenz-Deck importieren", "",
            "YGOPro-Deck (*.ydk);;Alle Dateien (*)",
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            QMessageBox.warning(self, "Import fehlgeschlagen", str(exc))
            return
        meta = _ReferenceMetaDialog(
            os.path.splitext(os.path.basename(path))[0], self
        )
        if meta.exec() != QDialog.DialogCode.Accepted:
            return
        name, source, format_date = meta.values()
        deck_id, report = ydb.import_deck_ydk(
            self.repo.db_path, name, text,
            kind="reference", source=source, format_date=format_date,
        )
        if deck_id is None:
            QMessageBox.warning(
                self, "Import fehlgeschlagen",
                "Keine der Karten wurde in der Datenbank gefunden. "
                "Eventuell hilft ein Daten-Update (Menü 'Daten').",
            )
            return
        lines = import_report_lines(report)
        if len(lines) > 1:
            QMessageBox.information(
                self, "Referenz-Deck importiert", "\n\n".join(lines)
            )
        self._reload()

    def _delete(self) -> None:
        item = self.listing.currentItem()
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:
            return
        reply = QMessageBox.question(
            self, "Referenz-Deck löschen",
            f"'{item.text()}' aus dem Korpus löschen?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            ydb.delete_deck(self.repo.db_path, item.data(Qt.ItemDataRole.UserRole))
            self._reload()


def _format_corpus_diff(d: dict) -> str:
    """Korpus-Vergleich als lesbarer Text (gemeinsam von Dialog/Tests nutzbar)."""
    lines = [
        f"Referenz: {d['ref_name']}",
        f"Übereinstimmung: {d['shared_cards']}/{d['ref_cards']} Karten der "
        f"Referenzliste (Main+Extra)",
        f"Deine Karten: {d['my_total']}  ·  Referenz: {d['ref_total']}",
        "",
    ]
    if d["missing"]:
        lines.append(f"Fehlt dir ({len(d['missing'])}):")
        lines += [
            f"  +{m['diff']}  {m['name']}   "
            f"(du {m['mine']} / Referenz {m['theirs']})"
            for m in d["missing"]
        ]
    else:
        lines.append("Fehlt dir: nichts — alle Referenzkarten sind abgedeckt.")
    lines.append("")
    if d["extra"]:
        lines.append(f"Du hast extra ({len(d['extra'])}):")
        lines += [
            f"  +{e['diff']}  {e['name']}   "
            f"(du {e['mine']} / Referenz {e['theirs']})"
            for e in d["extra"]
        ]
    else:
        lines.append("Du hast extra: nichts.")
    return "\n".join(lines)


_ZONE_TITLES = (("main", "Main Deck"), ("extra", "Extra Deck"), ("side", "Side Deck"))


def _format_deck_compare(c: dict) -> str:
    """Vergleich zweier eigener Decks je Zone als lesbarer Text."""
    other = c["other_name"]
    lines = [f"Vergleich mit: {other} (eigenes Deck)", ""]
    if c["same"]:
        lines.append("Beide Decks sind identisch.")
        return "\n".join(lines)
    for zone, title in _ZONE_TITLES:
        d = c["zones"][zone]
        lines.append(f"{title}: dieses Deck {d['my_total']} · {other} {d['ref_total']}")
        if not d["missing"] and not d["extra"]:
            lines.append("  gleich")
        if d["extra"]:
            lines.append(f"  Mehr in diesem Deck ({len(d['extra'])}):")
            lines += [f"    +{e['diff']}  {e['name']}   (hier {e['mine']} / dort {e['theirs']})"
                      for e in d["extra"]]
        if d["missing"]:
            lines.append(f"  Mehr in {other} ({len(d['missing'])}):")
            lines += [f"    +{m['diff']}  {m['name']}   (hier {m['mine']} / dort {m['theirs']})"
                      for m in d["missing"]]
        lines.append("")
    return "\n".join(lines).rstrip()


class DeckCorpusDiffDialog(QDialog):
    """Vergleicht das aktuelle Deck kopiengenau mit einem zweiten: einem
    anderen eigenen Deck (je Zone, inkl. Side) oder einer Korpus-/Referenz-
    Liste (Main+Extra: was fehlt dir, was hast du extra). Reine Anzeige;
    aendert nichts am Deck. 'ref_cb' traegt (deck_id, 'own'|'ref')."""

    def __init__(self, repo: "CardRepository", deck_id: int, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.deck_id = deck_id
        self.setWindowTitle("Deck-Vergleich")
        self.resize(560, 620)

        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Vergleichen mit:"))
        self.ref_cb = QComboBox()
        for d in ydb.list_decks(repo.db_path):
            if d["deck_id"] != deck_id:
                self.ref_cb.addItem(f"Eigenes Deck: {d['name']}", (d["deck_id"], "own"))
        for d in ydb.list_reference_decks(repo.db_path):
            label = f"Referenz: {d['name']}"
            if d["format_date"]:
                label += f" ({d['format_date']})"
            self.ref_cb.addItem(label, (d["deck_id"], "ref"))
        self.ref_cb.currentIndexChanged.connect(self._update)
        row.addWidget(self.ref_cb, stretch=1)
        layout.addLayout(row)

        self.report = QTextBrowser()
        layout.addWidget(self.report, stretch=1)

        btns = QHBoxLayout()
        btns.addStretch()
        close_btn = QPushButton("Schließen")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(close_btn)
        layout.addLayout(btns)

        self._update()

    def _update(self) -> None:
        data = self.ref_cb.currentData()
        if data is None:
            self.report.setPlainText("")
            return
        other_id, kind = data
        try:
            if kind == "own":
                text = _format_deck_compare(
                    ydb.deck_compare(self.repo.db_path, self.deck_id, other_id))
            else:
                text = _format_corpus_diff(
                    ydb.deck_corpus_diff(self.repo.db_path, self.deck_id, other_id))
        except ValueError as exc:
            text = str(exc)
        self.report.setPlainText(text)


class ShoppingListDialog(QDialog):
    """Einkaufsliste: welche Karten fehlen, um alle eigenen Decks
    gleichzeitig aus dem Bestand zu bauen (Referenz-Decks zaehlen nicht).
    Doppelklick zeigt die Karte, 'Exportieren…' schreibt .txt/.pdf/.md/.csv,
    'Gekauft' bucht die markierten Karten mit ihrer Fehlmenge in die
    Sammlung (Druck ohne Set; 'bought' zaehlt die gebuchten Karten). Die
    Deck-Auswahl zeigt nur, was einem Deck fehlt (wie „⚠ fehlt n“)."""

    COLUMNS = ["Karte", "Fehlt", "Benötigt", "Im Bestand", "Decks"]

    def __init__(self, repo: CardRepository, parent=None,
                 deck_id: int | None = None):
        super().__init__(parent)
        self.repo = repo
        self.bought = 0
        self.setWindowTitle("Einkaufsliste — eigene Decks und Wunschliste")
        self.resize(760, 520)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        top.addWidget(self.summary, stretch=1)
        top.addWidget(QLabel("Deck:"))
        self.deck_cb = QComboBox()
        self.deck_cb.addItem("(alle + Wunschliste)", None)
        for d in ydb.list_decks(repo.db_path):
            self.deck_cb.addItem(d["name"], d["deck_id"])
        self.deck_cb.setToolTip(
            "Nur zeigen, was diesem Deck fehlt — wie „⚠ fehlt n“ im Deck-Tab "
            "(Kopien in anderen eigenen Decks binden Bestand)")
        if deck_id is not None:
            self.deck_cb.setCurrentIndex(max(self.deck_cb.findData(deck_id), 0))
        self.deck_cb.currentIndexChanged.connect(lambda _i: self.reload())
        top.addWidget(self.deck_cb)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.cellDoubleClicked.connect(self._open_card)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        lay.addWidget(self.table, stretch=1)
        row = QHBoxLayout()
        self.hint = hint = QLabel()
        hint.setWordWrap(True)
        hint.setObjectName("HintLabel")
        row.addWidget(hint, stretch=1)
        self.bought_btn = QPushButton("Gekauft")
        self.bought_btn.setToolTip(
            "Markierte Karten mit ihrer Fehlmenge in die Sammlung buchen "
            "(als Druck ohne Set — Set/Sprache später im Sammlung-Tab "
            "über „Drucke“ setzen)")
        self.bought_btn.clicked.connect(self.mark_bought)
        row.addWidget(self.bought_btn)
        self.export_btn = QPushButton("Exportieren…")
        self.export_btn.clicked.connect(self._export)
        row.addWidget(self.export_btn)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.reload()

    def _deck(self) -> int | None:
        return self.deck_cb.currentData()

    def _scope(self) -> str:
        return "" if self._deck() is None else f"für {self.deck_cb.currentText()}"

    def reload(self) -> None:
        deck = self._deck()
        items = (ydb.shopping_list(self.repo.db_path) if deck is None
                 else ydb.deck_shopping_list(self.repo.db_path, deck))
        self.hint.setText(
            "Bedarf = alle eigenen Decks gleichzeitig aufgebaut (Kopien in "
            "anderen Decks binden Bestand), mindestens die Menge auf der "
            "Wunschliste." if deck is None else
            "Bedarf = dieses Deck; Kopien, die in anderen eigenen Decks "
            "stecken, zählen als gebunden (wie „⚠ fehlt n“ im Deck-Tab).")
        self.table.setRowCount(0)
        for item in items:
            r = self.table.rowCount()
            self.table.insertRow(r)
            name = QTableWidgetItem(item["name"])
            name.setData(Qt.ItemDataRole.UserRole, item["card_id"])
            name.setData(Qt.ItemDataRole.UserRole + 1, item["missing"])
            name.setToolTip("Doppelklick: Kartendetails")
            self.table.setItem(r, 0, name)
            for col, key in ((1, "missing"), (2, "needed"), (3, "owned")):
                cell = QTableWidgetItem(str(item[key]))
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r, col, cell)
            sources = [f"{d} {n}x" for d, n in item["decks"]]
            if item["wish"]:
                sources.append(f"Wunschliste {item['wish']}x")
            self.table.setItem(r, 4, QTableWidgetItem(", ".join(sources)))
        copies = sum(i["missing"] for i in items)
        scope = self._scope()
        if items:
            self.summary.setText(f"{len(items)} Karte(n), {copies} fehlende "
                                 "Kopie(n)" + (f" {scope}." if scope else "."))
        elif scope:
            self.summary.setText("Es fehlt nichts — dieses Deck ist aus dem "
                                 "Bestand baubar.")
        else:
            self.summary.setText("Es fehlt nichts — alle eigenen Decks sind aus "
                                 "dem Bestand baubar, die Wunschliste ist erfüllt.")
        self.export_btn.setEnabled(bool(items))
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.bought_btn.setEnabled(bool(self._selected()))

    def _selected(self) -> list[tuple[int, str, int]]:
        """(card_id, Name, Fehlmenge) der markierten Zeilen."""
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        out = []
        for r in rows:
            item = self.table.item(r, 0)
            if item is not None:
                out.append((item.data(Qt.ItemDataRole.UserRole), item.text(),
                            int(item.data(Qt.ItemDataRole.UserRole + 1))))
        return out

    def mark_bought(self) -> int:
        """Markierte Karten nach Rueckfrage mit ihrer Fehlmenge in die
        Sammlung buchen. Rueckgabe: Anzahl gebuchter Karten."""
        chosen = self._selected()
        if not chosen:
            return 0
        copies = sum(n for _c, _name, n in chosen)
        what = (f"„{chosen[0][1]}“ ({copies}x)" if len(chosen) == 1
                else f"{len(chosen)} Karten ({copies} Kopien)")
        answer = QMessageBox.question(
            self, "Gekauft",
            f"{what} in die Sammlung buchen?\n\nDie Kopien kommen als Druck "
            "ohne Set in den Bestand; Set und Sprache kannst du im "
            "Sammlung-Tab über „Drucke“ nachtragen.")
        if answer != QMessageBox.StandardButton.Yes:
            return 0
        ydb.add_many_to_collection(self.repo.db_path,
                                   [(card_id, n) for card_id, _name, n in chosen])
        self.bought += len(chosen)
        self.reload()
        navigation.show_status(f"In die Sammlung gebucht: {what}")
        return len(chosen)

    def _open_card(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item is not None:
            navigation.open_card(item.data(Qt.ItemDataRole.UserRole))

    def _export(self) -> None:
        path, selected = QFileDialog.getSaveFileName(
            self, "Einkaufsliste exportieren", "einkaufsliste.txt",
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
        db, deck, scope = self.repo.db_path, self._deck(), self._scope()
        try:
            if ext == ".csv":
                write_csv_file(path, ydb.export_shopping_list_csv(db, deck))
            elif ext == ".md":
                write_text_file(path, ydb.export_shopping_list_markdown(db, deck, scope))
            elif ext == ".pdf":
                write_text_pdf(path, ydb.export_shopping_list_text(db, deck, scope))
            else:
                write_text_file(path, ydb.export_shopping_list_text(db, deck, scope))
        except OSError as exc:
            QMessageBox.warning(self, "Export fehlgeschlagen", str(exc))
            return
        self.summary.setText(self.summary.text().split("  ·  ")[0]
                             + f"  ·  exportiert nach {path}")
        navigation.show_status(f"Einkaufsliste exportiert nach {path}")


class SidePlanDialog(QDialog):
    """Side-Plan anlegen/bearbeiten: Name, Notiz und zwei Spalten -- 'Rein'
    listet die Side-Deck-Karten, 'Raus' die Main/Extra-Karten, je mit
    Anzahl 0…Kopien. Die Pruefung (side_plan_preview) laeuft live mit und
    blockiert nie. Speichert erst mit 'Speichern'."""

    def __init__(self, repo: CardRepository, deck_id: int,
                 plan_id: int | None = None, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.deck_id = deck_id
        self.plan_id = plan_id
        self.setWindowTitle("Side-Plan bearbeiten" if plan_id else "Neuer Side-Plan")
        self.resize(720, 560)
        db = repo.db_path
        plan = ydb.get_side_plan(db, plan_id) if plan_id else None
        chosen = ydb.side_plan_cards(db, plan_id) if plan_id else {"in": {}, "out": {}}

        v = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit(plan["name"] if plan else "")
        self.name_edit.setPlaceholderText("z. B. gegen Snake-Eye, Going Second")
        form.addRow("Matchup:", self.name_edit)
        self.notes_edit = QPlainTextEdit((plan["notes"] or "") if plan else "")
        self.notes_edit.setPlaceholderText("Warum? Worauf achten?")
        self.notes_edit.setFixedHeight(64)
        form.addRow("Notiz:", self.notes_edit)
        v.addLayout(form)

        cols = QHBoxLayout()
        side = ydb.deck_cards(db, deck_id, "side")
        main_extra = (list(ydb.deck_cards(db, deck_id, "main"))
                      + list(ydb.deck_cards(db, deck_id, "extra")))
        self.in_table = self._card_table(side, chosen["in"])
        self.out_table = self._card_table(main_extra, chosen["out"])
        for title, note, table in (
            ("Rein", "aus dem Side Deck", self.in_table),
            ("Raus", "aus Main/Extra", self.out_table),
        ):
            box = QVBoxLayout()
            box.addWidget(section_label(title, note))
            box.addWidget(table, stretch=1)
            cols.addLayout(box)
        v.addLayout(cols, stretch=1)
        if not side:
            hint = QLabel("Das Side Deck ist leer — lege zuerst Karten mit "
                          "„+ Side…“ oder „→ Side“ hinein.")
            hint.setObjectName("HintLabel")
            hint.setWordWrap(True)
            v.addWidget(hint)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        v.addWidget(self.summary)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.ok_btn = QPushButton("Speichern")
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self._save)
        row.addWidget(self.ok_btn)
        v.addLayout(row)
        self.name_edit.textChanged.connect(self._update)
        self._update()

    def _card_table(self, rows, chosen: dict[int, int]) -> QTableWidget:
        table = QTableWidget(len(rows), 2)
        table.setHorizontalHeaderLabels(["Karte", "Anzahl"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(1, 70)
        for i, r in enumerate(rows):
            item = QTableWidgetItem(f"{r['name']}  ({r['quantity']}×)")
            item.setData(Qt.ItemDataRole.UserRole, r["card_id"])
            table.setItem(i, 0, item)
            spin = QSpinBox()
            spin.setRange(0, int(r["quantity"]))
            spin.setValue(min(chosen.get(r["card_id"], 0), int(r["quantity"])))
            spin.valueChanged.connect(self._update)
            table.setCellWidget(i, 1, spin)
        return table

    @staticmethod
    def _counts(table: QTableWidget) -> dict[int, int]:
        out = {}
        for i in range(table.rowCount()):
            n = table.cellWidget(i, 1).value()
            if n:
                out[table.item(i, 0).data(Qt.ItemDataRole.UserRole)] = n
        return out

    def spin_for(self, direction: str, card_id: int) -> QSpinBox | None:
        """Spinbox einer Karte ('in'/'out') -- fuer Tests und Fokus."""
        table = self.in_table if direction == "in" else self.out_table
        for i in range(table.rowCount()):
            if table.item(i, 0).data(Qt.ItemDataRole.UserRole) == card_id:
                return table.cellWidget(i, 1)
        return None

    def values(self) -> tuple[dict[int, int], dict[int, int]]:
        return self._counts(self.in_table), self._counts(self.out_table)

    def _update(self) -> None:
        ins, outs = self.values()
        notes = ydb.side_plan_preview(self.repo.db_path, self.deck_id, ins, outs)
        text = f"Rein {sum(ins.values())} · Raus {sum(outs.values())}"
        text += ("  —  ⚠ " + "; ".join(notes)) if notes else "  —  ✓ stimmig"
        self.summary.setText(text)
        self.ok_btn.setEnabled(bool(self.name_edit.text().strip()))

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            return
        db = self.repo.db_path
        notes = self.notes_edit.toPlainText()
        if self.plan_id is None:
            self.plan_id = ydb.create_side_plan(db, self.deck_id, name, notes)
        else:
            ydb.update_side_plan(db, self.plan_id, name, notes)
        ins, outs = self.values()
        ydb.set_side_plan_cards(db, self.plan_id, ins, outs)
        self.accept()


class StarthandStatsDialog(QDialog):
    """Starthand-Statistik: zieht viele Haende (simulate_opening_hands) und
    zeigt, wie oft mindestens eine, zwei oder drei Kombo-Linien startbar
    sind, wie oft Linie + Handtrap zusammenkommen, welche Linien am
    haeufigsten gehen und Beispiel-Bricks."""

    HANDS = 10000

    def __init__(self, repo: CardRepository, deck_id: int, hand_size: int = 5,
                 parent=None, rng=None):
        super().__init__(parent)
        self.repo = repo
        self.deck_id = deck_id
        self._rng = rng
        self.result: dict = {}
        self.setWindowTitle("Starthand-Statistik")
        self.resize(620, 560)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Handgröße:"))
        self.hand_cb = QComboBox()
        self.hand_cb.addItem("5 (First)", 5)
        self.hand_cb.addItem("6 (Second)", 6)
        self.hand_cb.setCurrentIndex(max(self.hand_cb.findData(hand_size), 0))
        self.hand_cb.currentIndexChanged.connect(self.recompute)
        row.addWidget(self.hand_cb)
        self.again_btn = QPushButton("Neu ziehen")
        self.again_btn.clicked.connect(self.recompute)
        row.addWidget(self.again_btn)
        row.addStretch()
        v.addLayout(row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        v.addLayout(with_help(self.summary, "Zahlen verstehen#Starthand-Statistik"))
        v.addWidget(section_label("Linien", "wie oft startbar (≥1 Starter in der Hand)"))
        self.lines_table = QTableWidget(0, 3)
        self.lines_table.setHorizontalHeaderLabels(["Kombo-Linie", "Boss", "Startbar"])
        self.lines_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.lines_table.verticalHeader().setVisible(False)
        header = self.lines_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.lines_table.setColumnWidth(2, 80)
        v.addWidget(self.lines_table, stretch=1)
        v.addWidget(section_label("Beispiel-Bricks", "Hände ohne startbare Linie"))
        self.bricks = QListWidget()
        self.bricks.setWordWrap(True)
        v.addWidget(self.bricks, stretch=1)
        self.note = QLabel()
        self.note.setObjectName("HintLabel")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        v.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        self.recompute()

    def recompute(self) -> None:
        res = ydb.simulate_opening_hands(
            self.repo.db_path, self.deck_id, self.hand_cb.currentData(),
            n=self.HANDS, rng=self._rng)
        self.result = res
        self.lines_table.setRowCount(0)
        self.bricks.clear()
        self.note.setText("")
        if not res["deck_size"]:
            self.summary.setText("Das Main Deck ist leer.")
            return
        if not res["lines"]:
            self.summary.setText(
                "Keine Kombo-Linie hat einen Starter in diesem Main Deck. "
                "Stufe im Kombos-Tab Bausteine als „Starter“ ein, dann zeigt "
                "die Statistik, wie oft deine Linien startbar sind.")
            return
        dist = res["lines_dist"]
        self.summary.setText(
            f"Mindestens eine Linie startbar: <b>{pct(res['p_any_line'])}</b> · "
            f"Linie + Handtrap: <b>{pct(res['p_line_and_handtrap'])}</b> · "
            f"Brick: <b>{pct(res['p_brick'])}</b><br>"
            f"Startbare Linien je Hand: 0 → {pct(dist[0])} · 1 → {pct(dist[1])} · "
            f"2 → {pct(dist[2])} · 3+ → {pct(dist[3])}")
        cases = f"Starthänden mit {self.hand_cb.currentData()} Karten"
        self.summary.setToolTip(
            f"{often(res['p_any_line'], cases)} kannst du mindestens eine "
            "Kombo-Linie starten.\n"
            f"{often(res['p_line_and_handtrap'], cases)} hast du dazu noch "
            "eine Handtrap.\n"
            f"{often(res['p_brick'], cases)} geht keine Linie (Brick).")
        for line in res["lines"]:
            r = self.lines_table.rowCount()
            self.lines_table.insertRow(r)
            self.lines_table.setItem(r, 0, QTableWidgetItem(line["name"]))
            self.lines_table.setItem(r, 1, QTableWidgetItem(line["boss"] or "—"))
            cell = QTableWidgetItem(pct(line["p"]))
            cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cell.setToolTip(f"{often(line['p'], cases)} ist diese Linie "
                            "startbar.")
            self.lines_table.setItem(r, 2, cell)
        for hand in res["brick_examples"]:
            self.bricks.addItem(" · ".join(hand))
        if not res["brick_examples"]:
            self.bricks.addItem("Kein Brick gezogen.")
        hands = f"{res['n']:,}".replace(",", ".")
        self.note.setText(
            f"Simulation mit {hands} Händen aus {res['deck_size']} Karten; "
            f"exakt gerechnet ist mindestens eine Linie zu "
            f"{pct(res['exact_any_line'])} startbar. Startbar heißt: ein "
            "Starter-Baustein der Linie liegt in der Hand.")


class BanlistDialog(QDialog):
    """Die TCG-Banliste: Status, Karte, Bestand und in welchen eigenen
    Decks sie steckt (Verstoesse hervorgehoben im Hinweis). Filter nach
    Text und Status, Doppelklick zeigt die Karte. 'Jetzt aktualisieren'
    ruft on_update (MainWindow.update_banlist; danach reload())."""

    COLUMNS = ["Status", "Name", "Bestand", "In eigenen Decks"]

    def __init__(self, repo: CardRepository, parent=None, on_update=None):
        super().__init__(parent)
        self.repo = repo
        self.setWindowTitle("TCG-Banliste")
        self.resize(760, 560)
        self.items: list[dict] = []
        lay = QVBoxLayout(self)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        top = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Karte filtern …")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.status_cb = QComboBox()
        self.status_cb.addItem("alle", None)
        for status in ydb.BAN_STATUS_ORDER:
            self.status_cb.addItem(ydb.BAN_STATUS_DE[status], status)
        self.status_cb.addItem("in eigenen Decks", "decks")
        self.status_cb.currentIndexChanged.connect(self._apply_filter)
        top.addWidget(self.filter, stretch=1)
        top.addWidget(self.status_cb)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 130), (2, 70), (3, 220)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(col, width)
        self.table.cellDoubleClicked.connect(self._open_card)
        lay.addWidget(self.table, stretch=1)
        row = QHBoxLayout()
        self.update_btn = QPushButton("Jetzt aktualisieren")
        self.update_btn.setToolTip("Aktuelle TCG-Banliste von YGOPRODeck laden "
                                   "(braucht Internet, ~0,5 MB)")
        self.update_btn.setEnabled(on_update is not None)
        if on_update is not None:
            self.update_btn.clicked.connect(on_update)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        row.addWidget(self.update_btn)
        row.addStretch()
        row.addWidget(close)
        lay.addLayout(row)
        self.reload()

    def reload(self) -> None:
        db = self.repo.db_path
        self.items = ydb.list_banlist(db)
        date = ydb.banlist_date(db)
        if date is None:
            self.info.setText(
                "Noch keine Banliste geladen. „Jetzt aktualisieren“ lädt die "
                "aktuelle TCG-Liste (auch jedes Kartendaten-Update bringt sie mit).")
        else:
            counts = {s: sum(i["status"] == s for i in self.items)
                      for s in ydb.BAN_STATUS_ORDER}
            issues = sum(len(ydb.deck_banlist_issues(db, d["deck_id"])) > 0
                         for d in ydb.list_decks(db))
            stand = datetime.date.fromisoformat(date).strftime("%d.%m.%Y")
            self.info.setText(
                f"Stand: abgerufen am {stand} · "
                + ", ".join(f"{n} {ydb.BAN_STATUS_DE[s].lower()}"
                            for s, n in counts.items())
                + (f" · ⚠ {issues} eigene(s) Deck(s) mit Verstößen (siehe Deck-Tab)"
                   if issues else " · deine Decks halten die Liste ein")
                + ". Die Banliste warnt nur, sie blockiert nichts.")
        self.table.setRowCount(len(self.items))
        for r, i in enumerate(self.items):
            over = any(n > i["limit"] for _d, n in i["decks"])
            cells = (
                f"{ydb.BAN_MARK[i['status']]} {ydb.ban_label(i['status'])}",
                i["name"],
                str(i["owned"]) if i["owned"] else "—",
                ", ".join(f"{d} {n}x" for d, n in i["decks"]) + ("  ⚠" if over else ""),
            )
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 1:
                    item.setData(Qt.ItemDataRole.UserRole, i["card_id"])
                    item.setToolTip(i["name_en"])
                if col == 3 and over:
                    item.setToolTip(f"Mehr als {i['limit']} Kopie(n) in einem Deck")
                self.table.setItem(r, col, item)
        self._apply_filter()

    def _apply_filter(self, *_a) -> None:
        needle = self.filter.text().strip().casefold()
        status = self.status_cb.currentData()
        for r, i in enumerate(self.items):
            hit = (not needle or needle in i["name"].casefold()
                   or needle in i["name_en"].casefold())
            if status == "decks":
                hit = hit and bool(i["decks"])
            elif status:
                hit = hit and i["status"] == status
            self.table.setRowHidden(r, not hit)

    def visible_ids(self) -> list[int]:
        return [self.table.item(r, 1).data(Qt.ItemDataRole.UserRole)
                for r in range(self.table.rowCount()) if not self.table.isRowHidden(r)]

    def _open_card(self, row: int, _col: int = 0) -> None:
        item = self.table.item(row, 1)
        if item is not None:
            navigation.open_card(item.data(Qt.ItemDataRole.UserRole))


# ---------------------------------------------------------------------------
# Werkzeuge: Small World, Deck-Statistik, Aufdecken-/Verbannen-Rechner
# ---------------------------------------------------------------------------

class _CardDetailMixin:
    """Doppelklick auf eine Karte -> read-only Detail-Pop-up (eine Instanz
    je Dialog). Ein modaler Werkzeug-Dialog kann nicht in den Suche-Tab
    springen, darum das Pop-up statt navigation.open_card."""

    _detail: CardDetailDialog | None = None

    def show_card(self, card_id) -> None:
        if card_id is None:
            return
        if self._detail is None:
            self._detail = CardDetailDialog(self.repo, self)
        self._detail.load(card_id)
        self._detail.show()
        self._detail.raise_()


class SmallWorldDialog(_CardDetailMixin, QDialog):
    """Small-World-Brueckenfinder: Handmonster und Ziel waehlen (aus dem
    Main Deck oder per Suche), Ergebnis sind Bruecken mit GENAU EINER
    Uebereinstimmung zu beiden -- je Bruecke steht, welche."""

    def __init__(self, repo: CardRepository, deck_id: int | None = None,
                 parent=None):
        super().__init__(parent)
        self.repo = repo
        self.deck_id = deck_id
        self.result: dict = {}
        self.setWindowTitle("Small-World-Brücken")
        self.resize(600, 560)
        v = QVBoxLayout(self)
        intro = QLabel(
            "Small World: ein Monster aus der Hand zeigen, ein Monster aus dem "
            "Deck als Brücke zeigen, dann das Ziel aus dem Deck nehmen — je "
            "Schritt muss <b>genau eine</b> Eigenschaft gleich sein (Typ, "
            "Eigenschaft, Stufe, ATK oder DEF).")
        intro.setWordWrap(True)
        v.addWidget(intro)
        cands = (ydb.small_world_candidates(repo.db_path, deck_id)
                 if deck_id is not None else [])
        form = QFormLayout()
        self.hand_cb, hand_row = self._picker_row(cands, "Handkarte wählen")
        self.target_cb, target_row = self._picker_row(cands, "Zielkarte wählen")
        if self.target_cb.count() > 1:
            self.target_cb.setCurrentIndex(1)
        form.addRow("Hand:", hand_row)
        form.addRow("Ziel:", target_row)
        v.addLayout(form)
        self.deck_only = QCheckBox("Nur Brücken aus dem Main Deck dieses Decks")
        self.deck_only.setChecked(deck_id is not None)
        self.deck_only.setEnabled(deck_id is not None)
        self.deck_only.toggled.connect(self.recompute)
        v.addWidget(self.deck_only)
        self.head = section_label("Brücken")
        v.addWidget(self.head)
        self.list = EmptyHintList("Hand- und Zielkarte wählen.")
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.itemDoubleClicked.connect(
            lambda it: self.show_card(it.data(Qt.ItemDataRole.UserRole)))
        v.addWidget(self.list, stretch=1)
        self.note = QLabel()
        self.note.setObjectName("HintLabel")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        v.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        self.hand_cb.currentIndexChanged.connect(self.recompute)
        self.target_cb.currentIndexChanged.connect(self.recompute)
        self.recompute()

    def _picker_row(self, cands: list[dict], title: str):
        cb = QComboBox()
        # Lange Kartennamen duerfen den Dialog nicht ueber 821 px treiben.
        cb.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        cb.setMinimumContentsLength(18)
        for c in cands:
            cb.addItem(c["name"], c["card_id"])
        btn = QPushButton("Suchen…")
        btn.setToolTip("Beliebige Karte aus der Datenbank wählen")
        btn.clicked.connect(lambda: self._search_into(cb, title))
        row = QHBoxLayout()
        row.addWidget(cb, stretch=1)
        row.addWidget(btn)
        return cb, row

    def _search_into(self, cb: QComboBox, title: str) -> None:
        dlg = CardSearchDialog(self.repo, self, title=title, ok_text="Übernehmen")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.set_card(cb, dlg.chosen_card_id())

    def set_card(self, cb: QComboBox, card_id) -> None:
        """Karte im Waehler setzen (fehlt sie, wird sie angehaengt)."""
        if card_id is None:
            return
        idx = cb.findData(card_id)
        if idx < 0:
            card = self.repo.get_card(card_id)
            cb.addItem((card["name_de"] or card["name"]) if card else str(card_id),
                       card_id)
            idx = cb.count() - 1
        cb.setCurrentIndex(idx)

    def recompute(self, *_a) -> None:
        self.list.clear()
        self.note.setText("")
        hand, target = self.hand_cb.currentData(), self.target_cb.currentData()
        if hand is None or target is None:
            self.list.set_hint(
                "Hand- und Zielkarte wählen — „Suchen…“ findet jede Karte."
                if self.deck_id is None else
                "Keine Monster mit Stufe im Main Deck — „Suchen…“ findet jede Karte.")
            set_section_text(self.head, "Brücken")
            return
        deck = self.deck_id if self.deck_only.isChecked() else None
        res = ydb.small_world_bridges(self.repo.db_path, hand, target, deck)
        self.result = res
        if res["problem"]:
            self.list.set_hint(res["problem"])
            set_section_text(self.head, "Brücken")
            return
        self.note.setText(
            f"Hand: {monster_stats_text(res['hand'])}  →  "
            f"Ziel: {monster_stats_text(res['target'])}")
        self.list.set_hint(
            "Keine Brücke im Main Deck." if deck is not None
            else "Keine Brücke — keine Karte teilt mit beiden genau eine Eigenschaft.")
        owned = 0
        for b in res["bridges"]:
            via = (f"Hand ↔ {small_world_match_text(b['hand_match'], b)}  ·  "
                   f"Ziel ↔ {small_world_match_text(b['target_match'], b)}")
            extra = []
            if b["copies"]:
                extra.append(f"{b['copies']}× im Deck")
            extra.append(f"besessen {b['owned']}" if b["owned"] else "nicht im Besitz")
            owned += bool(b["owned"])
            item = QListWidgetItem(f"{b['name']}\n    {via}  ·  {', '.join(extra)}")
            item.setData(Qt.ItemDataRole.UserRole, b["card_id"])
            item.setToolTip(monster_stats_text(b))
            self.list.addItem(item)
        n = len(res["bridges"])
        set_section_text(self.head, f"Brücken ({n})",
                         f"{owned} davon besessen · Doppelklick zeigt die Karte")


def _named(rows, table: dict | None = None) -> list[tuple[str, int]]:
    return [((table or {}).get(k, k), n) for k, n in rows]


_EXTRA_KIND_DE = {"fusion": "Fusion", "synchro": "Synchro", "xyz": "Xyz",
                  "link": "Link", "other": "Sonstige"}

# Zonen-Auswahl der Statistik: (Beschriftung, Zonen).
_STATS_ZONES = (
    ("Main Deck", ("main",)),
    ("Extra Deck", ("extra",)),
    ("Main + Extra", ("main", "extra")),
    ("Side Deck", ("side",)),
)


class DeckStatsDialog(QDialog):
    """Zusammensetzung eines Decks als Balken: Kartenarten, Stufen-Kurve,
    Eigenschaften, Typen, Zauber-/Fallenarten, Archetypen, Ø ATK."""

    TOP_ARCHETYPES = 8

    def __init__(self, repo: CardRepository, deck_id: int, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.deck_id = deck_id
        self.comp: dict = {}
        self.setWindowTitle("Deck-Statistik")
        self.resize(640, 600)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Bereich:"))
        self.zone_cb = QComboBox()
        for label, zones in _STATS_ZONES:
            self.zone_cb.addItem(label, zones)
        self.zone_cb.currentIndexChanged.connect(self.recompute)
        row.addWidget(self.zone_cb)
        row.addStretch()
        v.addLayout(row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        v.addWidget(self.summary)
        self.charts: dict[str, BarChart] = {}
        self._heads: dict[str, tuple[QLabel, str]] = {}
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 4, 0)
        layout = (("categories", "Kartenarten"), ("levels", "Stufen (Monster)"),
                  ("attributes", "Eigenschaften"), ("races", "Typen"),
                  ("spell_kinds", "Zauber"), ("trap_kinds", "Fallen"),
                  ("extra_kinds", "Extra Deck"), ("archetypes", "Archetypen"))
        for i, (key, title) in enumerate(layout):
            box = QVBoxLayout()
            head = section_label(title)
            self._heads[key] = (head, title)
            chart = BarChart("keine")
            self.charts[key] = chart
            box.addWidget(head)
            box.addWidget(chart)
            box.addStretch()
            grid.addLayout(box, i // 2, i % 2)
        grid.setRowStretch(len(layout) // 2, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(body)
        v.addWidget(scroll, stretch=1)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        v.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        self.recompute()

    def recompute(self, *_a) -> None:
        zones = self.zone_cb.currentData()
        c = ydb.deck_composition(self.repo.db_path, self.deck_id, zones)
        self.comp = c
        cats = c["categories"]
        self.charts["categories"].set_data(
            [(CATEGORY_DE[k], cats[k]) for k in CATEGORY_ORDER if cats[k]])
        self.charts["levels"].set_data(
            [(f"★{lv}", n) for lv, n in c["levels"]])
        self.charts["attributes"].set_data(_named(c["attributes"], ATTR_DE))
        self.charts["races"].set_data(_named(c["races"], RACE_DE))
        self.charts["spell_kinds"].set_data(_named(c["spell_kinds"], SPELL_KIND_DE))
        self.charts["trap_kinds"].set_data(_named(c["trap_kinds"], TRAP_KIND_DE))
        self.charts["extra_kinds"].set_data(_named(c["extra_kinds"], _EXTRA_KIND_DE))
        arch = c["archetypes"][:self.TOP_ARCHETYPES]
        rest = sum(n for _, n in c["archetypes"][self.TOP_ARCHETYPES:])
        rows = list(arch) + ([("weitere", rest)] if rest else [])
        if c["no_archetype"]:
            rows.append(("ohne Archetyp", c["no_archetype"]))
        self.charts["archetypes"].set_data(rows)
        for key, chart in self.charts.items():
            n = sum(x for _, x in chart.rows())
            head, title = self._heads[key]
            set_section_text(head, title, f"{n} Karten" if n else "")
        if not c["total"]:
            self.summary.setText("Dieser Bereich ist leer.")
            return
        parts = [f"<b>{c['total']}</b> Karten",
                 " · ".join(f"{CATEGORY_DE[k]} {cats[k]}"
                            for k in CATEGORY_ORDER if cats[k])]
        if c["avg_atk"] is not None:
            parts.append(f"Ø ATK der Monster <b>{c['avg_atk']:.0f}</b>"
                         + (f" (ohne {c['atk_unknown']}× ATK ?)"
                            if c["atk_unknown"] else ""))
        self.summary.setText(" — ".join(parts))


class DrawCalcDialog(QDialog):
    """Allgemeiner Rechner fuer Aufdecken/Ziehen (P(>= k Zielkopien unter n
    Karten)) und Verbannen (P(>= 1 Zielkopie bleibt nach b verdeckt
    verbannten Karten)). Mit dem Deck vorbelegt, alle Werte frei."""

    def __init__(self, repo: CardRepository, deck_id: int | None = None,
                 parent=None):
        super().__init__(parent)
        self.repo = repo
        self.setWindowTitle("Aufdecken- & Verbannen-Rechner")
        self.resize(560, 640)
        v = QVBoxLayout(self)
        cards = (ydb.deck_main_cards(repo.db_path, deck_id)
                 if deck_id is not None else [])
        size = sum(c["copies"] for c in cards) or 40
        top = QFormLayout()
        self.n_deck = QSpinBox()
        self.n_deck.setRange(1, 100)
        self.n_deck.setValue(size)
        self.n_deck.setToolTip("Karten im Stapel, aus dem aufgedeckt, gezogen "
                               "oder verbannt wird (Main Deck; für "
                               "Extravagance das Extra Deck)")
        top.addRow("Karten im Stapel:", self.n_deck)
        v.addLayout(top)
        v.addWidget(section_label(
            "Zielkarten", "ankreuzen — die Kopien werden addiert"))
        self.cards = EmptyHintList("Kein Deck — Zielkopien unten eintragen.")
        for c in cards:
            item = QListWidgetItem(f"{c['copies']}× {c['name']}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, c["copies"])
            self.cards.addItem(item)
        self.cards.itemChanged.connect(self._sum_checked)
        self.cards.setMinimumHeight(5 * (self.fontMetrics().height() + 6))
        v.addWidget(self.cards, stretch=1)
        form = QFormLayout()
        self.m = QSpinBox()
        self.m.setRange(0, 100)
        self.m.setValue(3 if not cards else 0)
        form.addRow("Zielkopien im Stapel:", self.m)
        v.addLayout(form)

        reveal = QGroupBox("Aufdecken oder ziehen")
        rf = QFormLayout(reveal)
        self.n_seen = QSpinBox()
        self.n_seen.setRange(0, 100)
        self.n_seen.setValue(6)
        self.n_seen.setToolTip("z. B. 6 bei Pot of Prosperity, 5 für die "
                               "Starthand als First, 6 als Second")
        self.k = QSpinBox()
        self.k.setRange(1, 100)
        self.k.setValue(1)
        rf.addRow("Aufgedeckte Karten:", self.n_seen)
        rf.addRow("Mindestens Treffer:", self.k)
        self.reveal_result = QLabel()
        self.reveal_result.setWordWrap(True)
        rf.addRow(with_help(self.reveal_result,
                            "Zahlen verstehen#Aufdecken & Verbannen"))
        v.addWidget(reveal)

        banish = QGroupBox("Verdeckt verbannen")
        bf = QFormLayout(banish)
        self.b = QSpinBox()
        self.b.setRange(0, 100)
        self.b.setValue(10)
        self.b.setToolTip("z. B. 10 bei Pot of Desires, 3 oder 6 bei "
                          "Pot of Extravagance (aus dem Extra Deck)")
        bf.addRow("Verbannte Karten:", self.b)
        self.banish_result = QLabel()
        self.banish_result.setWordWrap(True)
        bf.addRow(with_help(self.banish_result,
                            "Zahlen verstehen#Aufdecken & Verbannen"))
        v.addWidget(banish)

        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        v.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        for spin in (self.n_deck, self.m, self.n_seen, self.k, self.b):
            spin.valueChanged.connect(self.recompute)
        self.recompute()

    def _sum_checked(self, *_a) -> None:
        total = sum(
            self.cards.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.cards.count())
            if self.cards.item(i).checkState() == Qt.CheckState.Checked)
        self.m.setValue(total)

    def recompute(self, *_a) -> None:
        n_deck, m = self.n_deck.value(), self.m.value()
        n, k, b = self.n_seen.value(), self.k.value(), self.b.value()
        problems = []
        if m > n_deck:
            problems.append("mehr Zielkopien als Karten im Stapel")
        if n > n_deck:
            problems.append("mehr aufgedeckte Karten als im Stapel")
        if b > n_deck:
            problems.append("mehr verbannte Karten als im Stapel")
        if problems:
            warn = "Prüfe die Werte: " + ", ".join(problems) + "."
            for label in (self.reveal_result, self.banish_result):
                label.setText(warn)
                label.setToolTip("")
            return
        p = ydb.hypergeom_at_least(n_deck, m, n, k)
        dist = ydb.hypergeom_distribution(n_deck, m, n)
        shown = " · ".join(f"genau {i}: {pct(q)}" for i, q in enumerate(dist[:4]))
        self.reveal_result.setText(
            f"P(≥ {k} von {m} Zielkopien unter {n} Karten) = <b>{pct(p)}</b>"
            f" — in etwa {round(p * 100)} von 100 Fällen.<br>{shown}")
        hits = "eine Zielkopie" if k == 1 else f"{k} Zielkopien"
        self.reveal_result.setToolTip(
            f"{often(p)} ist unter {n} aufgedeckten Karten mindestens {hits}.")
        keep = ydb.prob_keep_after_banish(n_deck, m, b)
        hit = ydb.hypergeom_at_least(n_deck, m, b, max(m, 1))
        self.banish_result.setText(
            f"P(≥ 1 Zielkopie bleibt im Stapel) = <b>{pct(keep)}</b>"
            + (f" · alle Zielkopien verbannt: {pct(hit)}" if m else ""))
        self.banish_result.setToolTip(
            f"{often(keep)} liegt nach dem Verbannen von {b} verdeckten "
            "Karten noch mindestens eine Zielkopie im Stapel.")
