"""Dialoge des Deck-Tabs: Kombo-aus-Deck, Referenz-Korpus, Listen-Diff,
Einkaufsliste, Side-Plan, Starthand-Statistik.

ComboFromDeckDialog (Bausteine aus Deck-Karten ankreuzen),
ReferenceDeckDialog (Meta-Listen als .ydk in den Korpus importieren;
binden keinen Bestand), DeckCorpusDiffDialog (kopiengenauer
Vergleich Main+Extra gegen eine Referenz-Liste) und ShoppingListDialog
(fehlende Karten ueber alle eigenen Decks, mit Export), SidePlanDialog
(je Matchup Karten rein/raus mit Live-Pruefung) und StarthandStatsDialog
(Monte-Carlo-Statistik der Startbarkeit je Kombo-Linie).
"""

from __future__ import annotations

import datetime
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout
)

import yugioh_db as ydb

from . import navigation
from .exporting import (
    resolve_export_path, write_csv_file, write_text_file, write_text_pdf
)
from .labels import ZONE_LABELS, import_report_lines, pct
from .repository import CardRepository
from .widgets import section_label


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
        v.addWidget(self.summary)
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
        for line in res["lines"]:
            r = self.lines_table.rowCount()
            self.lines_table.insertRow(r)
            self.lines_table.setItem(r, 0, QTableWidgetItem(line["name"]))
            self.lines_table.setItem(r, 1, QTableWidgetItem(line["boss"] or "—"))
            cell = QTableWidgetItem(pct(line["p"]))
            cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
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
