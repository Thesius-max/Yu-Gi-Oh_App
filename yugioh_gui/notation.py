"""Kombo-Notation als eingebettete Kurzreferenz (Blatt-Modul).

Geteilt von Kombos-Tab (Notation-Dialog) und Handbuch -- eigenes Modul,
damit keine View eine andere importiert. Dazu die Karten-Erkennung in
Schritten (step_card_order/step_card_ids) fuer Spielfeld-Begleiter und
Durchspielen-Dialog.
"""

def step_card_order(step: str, pieces: list[tuple[int, list[str]]]) -> list[int]:
    """Karten (card_ids) eines Kombo-Schritts in der Reihenfolge ihres
    ersten Auftretens im Text: Bausteine, deren deutscher oder englischer
    Name im Schritt steht (casefold). Laengere Namen zuerst, ihr Fundstueck
    wird ausgeblendet -- 'Branded Fusion' zaehlt dann nicht auch noch als
    'Fusion'. Kurznamen erkennt das bewusst nicht."""
    text = step.casefold()
    names = sorted(
        ((name.casefold(), cid) for cid, ns in pieces for name in ns if name),
        key=lambda x: -len(x[0]),
    )
    first: dict[int, int] = {}
    for name, cid in names:
        pos = text.find(name)
        if pos < 0:
            continue
        first[cid] = min(pos, first.get(cid, pos))
        text = text.replace(name, "\0" * len(name))   # Positionen bleiben stabil
    return sorted(first, key=first.get)


def step_card_ids(step: str, pieces: list[tuple[int, list[str]]]) -> set[int]:
    """Wie step_card_order, nur als Menge (Markierung im Spielfeld)."""
    return set(step_card_order(step, pieces))


# In-App-Kurzreferenz der Kombo-Notation (Langform: KOMBO-NOTATION.md).
# Eingebettet statt aus der Datei gelesen, damit sie auch im gepackten
# Build ohne Repo-Dateien verfuegbar ist.
NOTATION_MD = """\
### Schritt-Syntax

```
<AKTION> <Karte> (<Quelle>) [Req: <Bedingung>] -> <Folge> -> <Folge> | Lock: <Einschränkung>
```

Nur `<AKTION> <Karte>` ist Pflicht. **Ein Schritt = eine Aktion** — eine
Beschwörung *oder* eine Effekt-Aktivierung samt direkter Auflösung.
Beschwörungsformeln bekommen immer eine eigene Zeile (Tuner zuerst):

```
Synchro: Soul (2) + Bone (4) -> Red Rising (6)
Xyz: A (4) + B (4) -> Ziel (R4)      Link: A + B -> Ziel (L2)
```

- `->` verkettet Kosten → Wirkung → Resultat
- `| Lock: …` für dauerhafte Einschränkungen, die der Schritt auslöst
- `[Req: …]` für Bedingungen, damit der Schritt legal ist
- `(Ort)` = woher die Karte kommt, `(A -> B)` = Bewegung; offensichtliche
  Ziele entfallen (SS → Feld, Add → Hand)
- Doppelpunkt für die konkrete Wahl: `Add 1 Resonator (Deck): Darkness Resonator`
- Kurznamen sind okay, sobald eindeutig — die Bausteinliste ist die Legende

### Keywords

| Kürzel | Bedeutung |
|---|---|
| NS / SS | Normal / Special Summon |
| Flip | Flippbeschwörung (verdecktes Monster aufdecken) |
| Act | Zauber/Falle aktivieren |
| Eff, Eff1, Eff2 | (ersten/zweiten) Effekt aktivieren |
| Add | auf die Hand nehmen (Suche) |
| Send / Banish / Mill | verschieben / verbannen / Deck → GY |
| Draw / Discard / Set | ziehen / abwerfen / setzen |
| Synchro: / Xyz: / Link: / Fusion: | Beschwörungsformel (eigene Zeile) |
| GY / ED | Graveyard / Extra Deck |
| Lvl | Level, z. B. `Lvl ≤4` |

### Notizen der Kombo

```
Start: benötigte Hand-/Feldkarten
End: Endboard / was die Kombo erreicht
```
"""
