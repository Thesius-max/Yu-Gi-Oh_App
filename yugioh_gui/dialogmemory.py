"""Dialoge merken sich Groesse und Position (Blatt-Modul).

Ein app-weiter Event-Filter statt Code in jedem Dialog: Beim ERSTEN
Zeigen einer Dialog-Instanz stellt er die zuletzt gespeicherte Geometrie
ihrer Klasse wieder her (QSettings 'dialogs/<Klasse>/geometry'); ohne
gespeicherten Stand waechst der Dialog auf seinen Inhalt (sizeHint,
hoechstens 90 % des Bildschirms), damit Listen-Dialoge nicht zu klein
aufgehen. Beim Verbergen (Schliessen, OK, Abbrechen) wird gespeichert.

Gespeichert wird nur mit persist=True (MainWindow(restore_session=True));
Tests und einzelne Views bleiben ohne Spuren in QSettings. Erfasst werden
nur eigene Dialogklassen (Modul yugioh_gui.*), keine Qt-Standarddialoge
(Meldungen, Dateiauswahl, Eingabe, Fortschritt). Ein Dialog kann sich mit
setProperty("remember_geometry", False) ausnehmen.

Der Filter sieht das Show-Ereignis VOR QDialog.showEvent -- dort zentriert
Qt den Dialog ueber dem Eltern-Fenster (adjustPosition), also mit der hier
gesetzten Groesse; eine wiederhergestellte Position (WA_Moved) bleibt.
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QSettings, QSize
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox,
    QProgressDialog, QWidget,
)

_SKIP = (QMessageBox, QFileDialog, QInputDialog, QProgressDialog)
_DONE = "_dialog_memory_done"       # Instanz-Merker: nur einmal anpassen
_SCREEN_SHARE = 0.9                 # Inhaltsgroesse hoechstens so viel Bildschirm


def settings_key(dialog: QWidget) -> str:
    return f"dialogs/{type(dialog).__name__}/geometry"


def is_tracked(obj: QObject) -> bool:
    """Eigene Dialogklasse (yugioh_gui.*), kein Qt-Standarddialog, nicht
    ausgenommen."""
    return (isinstance(obj, QDialog) and not isinstance(obj, _SKIP)
            and type(obj).__module__.startswith("yugioh_gui")
            and obj.property("remember_geometry") is not False)


def fit_to_content(dialog: QWidget) -> None:
    """Dialog mindestens auf seine Inhaltsgroesse (sizeHint) bringen,
    begrenzt auf einen Teil des verfuegbaren Bildschirms."""
    hint = dialog.sizeHint()
    want = QSize(max(dialog.width(), hint.width()),
                 max(dialog.height(), hint.height()))
    screen = dialog.screen() or QApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry().size()
        want = want.boundedTo(QSize(int(avail.width() * _SCREEN_SHARE),
                                    int(avail.height() * _SCREEN_SHARE)))
    want = want.expandedTo(dialog.minimumSizeHint()).expandedTo(dialog.minimumSize())
    if want != dialog.size():
        dialog.resize(want)


class DialogMemory(QObject):
    """App-weiter Event-Filter (siehe Moduldoku). 'settings' liefert das
    QSettings-Objekt (Tests: Ini-Datei im Temp-Ordner)."""

    def __init__(self, persist: bool = False,
                 settings: Optional[Callable[[], QSettings]] = None,
                 parent: Optional[QObject] = None):
        super().__init__(parent)
        self.persist = persist
        self._settings = settings or QSettings

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.Show, QEvent.Type.Hide) and is_tracked(obj) \
                and obj.isWindow() and not event.spontaneous():
            if kind == QEvent.Type.Show:
                self._on_show(obj)
            else:
                self._on_hide(obj)
        return False

    def _on_show(self, dialog: QWidget) -> None:
        if dialog.property(_DONE):
            return
        dialog.setProperty(_DONE, True)
        geo = self._settings().value(settings_key(dialog)) if self.persist else None
        if geo is not None and dialog.restoreGeometry(geo):
            # Inhalt seit dem letzten Mal gewachsen (z. B. hoehere Schrift)?
            dialog.resize(dialog.size().expandedTo(dialog.minimumSizeHint()))
            return
        fit_to_content(dialog)

    def _on_hide(self, dialog: QWidget) -> None:
        if self.persist and dialog.property(_DONE):
            self._settings().setValue(settings_key(dialog), dialog.saveGeometry())


_instance: Optional[DialogMemory] = None


def install_dialog_memory(persist: bool,
                          owner: Optional[QObject] = None) -> Optional[DialogMemory]:
    """Filter einmal an der QApplication anbringen; ein weiterer Aufruf
    setzt nur 'persist' neu (das zuletzt gebaute Hauptfenster bestimmt).
    Mit 'owner' endet das Speichern, sobald dieses Fenster zerstoert ist --
    so schreibt nach einem Sitzungs-Fenster niemand mehr in QSettings."""
    global _instance
    app = QApplication.instance()
    if app is None:
        return None
    if _instance is None:
        _instance = DialogMemory(persist, parent=app)
        app.installEventFilter(_instance)
    inst = _instance
    inst.persist = persist
    if owner is not None and persist:
        def stop(*_a) -> None:
            inst.persist = False
        owner.destroyed.connect(stop)
    return inst
