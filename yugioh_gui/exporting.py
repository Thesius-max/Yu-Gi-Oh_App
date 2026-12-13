"""Datei-Helfer: .txt/.md woertlich, .csv mit BOM, PDF im Monospace-Satz;
zum Import Text aus .txt/.md bzw. aus der Textebene eines PDFs lesen.

Von Sammlungs- und Deck-Tab gemeinsam genutzt; QPdfWriter/QPdfDocument
gehoeren zu PySide6 (keine zusaetzliche Abhaengigkeit).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument


# ---------------------------------------------------------------------------
# Datei-Export (von Sammlungs- und Deck-Tab gemeinsam genutzt)
# ---------------------------------------------------------------------------

def write_text_file(path: str, text: str) -> None:
    """Text woertlich als UTF-8 mit Unix-Zeilenenden schreiben (.txt/.md)."""
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_csv_file(path: str, text: str) -> None:
    """CSV fuer Excel schreiben: UTF-8 mit BOM (sonst zeigt Excel Umlaute
    falsch); die Zeilenenden (CRLF) kommen schon vom csv-Writer."""
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(text)


def write_text_pdf(path: str, text: str) -> None:
    """Text unveraendert als PDF setzen (Monospace, A4). QPdfWriter gehoert
    zu PySide6 -- keine zusaetzliche Abhaengigkeit."""
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(15, 12, 15, 12), QPageLayout.Unit.Millimeter)
    doc = QTextDocument()
    font = QFont("Consolas")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(9)
    doc.setDefaultFont(font)
    doc.setPlainText(text)
    doc.print_(writer)


def read_text_file(path: str) -> str:
    """Textdatei lesen: UTF-8 (BOM egal), sonst Windows-1252 (aeltere
    Editoren/Excel). OSError reicht der Aufrufer weiter."""
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def read_pdf_text(path: str) -> str:
    """Text aller Seiten eines PDFs (QtPdf). Gescannte PDFs ohne Textebene
    liefern '' -- der Aufrufer meldet das. OSError, wenn das PDF sich nicht
    oeffnen laesst."""
    from PySide6.QtPdf import QPdfDocument   # erst beim Import laden

    doc = QPdfDocument()
    try:
        error = doc.load(path)
        if error != QPdfDocument.Error.None_:
            raise OSError(f"PDF lässt sich nicht lesen ({error.name}): {path}")
        pages = [doc.getAllText(i).text() for i in range(doc.pageCount())]
    finally:
        doc.close()
    return "\n".join(p.replace("\r\n", "\n").replace("\r", "\n")
                     for p in pages)


def resolve_export_path(
    path: str, selected: str, filter_to_ext: dict[str, str], default_ext: str,
) -> tuple[str, str]:
    """Bestimmt die Ziel-Endung aus dem Pfad oder -- falls keine angegeben --
    aus dem gewaehlten Dateifilter und ergaenzt sie. Rueckgabe (pfad, endung).
    'filter_to_ext' bildet ein Erkennungswort des Filterlabels auf die Endung
    ab (z.B. {'PDF': '.pdf', 'Markdown': '.md'})."""
    lower = path.lower()
    for ext in set(filter_to_ext.values()):
        if lower.endswith(ext):
            return path, ext
    ext = default_ext
    for key, e in filter_to_ext.items():
        if key in selected:
            ext = e
            break
    # Keine bekannte Endung -> anhaengen, auch wenn der Name schon einen
    # Punkt enthaelt ("RDA v1.2" wuerde sonst ohne Endung gespeichert).
    path += ext
    return path, ext
