"""Spruenge quer durch die App von ueberall (Blatt-Modul).

Kartendetails, Wortlaut-Lesehilfe und Spielfeld-Protokoll verweisen auf
Regelwerk-Kapitel, die „?“-Knoepfe an Kennzahlen auf Handbuch-Abschnitte; Regelwerk und Einkaufsliste oeffnen Karten-Details.
Exporte melden kurze Bestaetigungen an die Statusleiste (show_status).
Damit diese Stellen keine View importieren muessen (Regel: Views
importieren einander nie), registriert MainWindow hier die Sprungziele.
Gebundene Methoden werden schwach referenziert -- ein geschlossenes Fenster
haelt sich so nicht am Leben und wird nie mehr angesprungen. Ohne
Registrierung sind die Aufrufe No-ops (False).
"""

from __future__ import annotations

import inspect
import weakref
from typing import Any, Callable, Optional

_targets: dict[str, Any] = {}     # Art -> WeakMethod oder Funktion


def _register(kind: str, fn: Optional[Callable]) -> None:
    if fn is None:
        _targets.pop(kind, None)
    else:
        _targets[kind] = weakref.WeakMethod(fn) if inspect.ismethod(fn) else fn


def _call(kind: str, arg) -> bool:
    target = _targets.get(kind)
    fn = target() if isinstance(target, weakref.WeakMethod) else target
    if fn is None:
        return False
    try:
        fn(arg)
    except RuntimeError:        # Qt-Objekt des Fensters bereits geloescht
        return False
    return True


def set_rulebook_opener(fn: Optional[Callable[[str], None]]) -> None:
    """Sprungfunktion ins Regelwerk setzen (MainWindow) bzw. mit None entfernen."""
    _register("rulebook", fn)


def open_rulebook(key: str) -> bool:
    """Regelwerk-Kapitel 'key' zeigen; False, wenn niemand (mehr) da ist."""
    return bool(key) and _call("rulebook", key)


def set_manual_opener(fn: Optional[Callable[[str], None]]) -> None:
    """Sprungfunktion ins Handbuch setzen (MainWindow) bzw. entfernen."""
    _register("manual", fn)


def open_manual(topic: str) -> bool:
    """Handbuch an 'topic' zeigen: 'Kapitel' oder 'Kapitel#Ueberschrift'
    (die Ueberschrift eines Abschnitts darin). False ohne Hauptfenster."""
    return bool(topic) and _call("manual", topic)


def set_card_opener(fn: Optional[Callable[[int], None]]) -> None:
    """Funktion setzen, die die Details einer Karte zeigt (MainWindow)."""
    _register("card", fn)


def open_card(card_id: int) -> bool:
    """Details der Karte 'card_id' zeigen; False, wenn niemand da ist."""
    return card_id is not None and _call("card", int(card_id))


def set_status_sink(fn: Optional[Callable[[str], None]]) -> None:
    """Funktion setzen, die kurze Meldungen in der Statusleiste zeigt
    (MainWindow) bzw. mit None entfernen."""
    _register("status", fn)


def show_status(text: str) -> bool:
    """Kurze Bestaetigung ("Exportiert nach …") in die Statusleiste; ohne
    Hauptfenster (Tests, einzelne Views) ein No-op (False)."""
    return bool(text) and _call("status", str(text))
