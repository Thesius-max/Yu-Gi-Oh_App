"""Handbuch-Tab: statische Abschnitte, im Code eingebettet.

_MANUAL_SECTIONS haelt die Markdown-Texte (kein Datei-Zugriff, damit
der gepackte Build sie sicher findet); HelpView rendert sie.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout

from .docview import DocView
from .notation import NOTATION_MD


# ---------------------------------------------------------------------------
# Benutzerhandbuch (eigener Tab)
# ---------------------------------------------------------------------------

# Das Handbuch ist eingebettet (nicht aus einer Datei gelesen), damit es auch
# im gepackten Build ohne Repo-Dateien vollstaendig vorliegt -- gleiche
# Begruendung wie bei NOTATION_MD. Jeder Eintrag: (Titel, Markdown). Die
# Reihenfolge ist die Lese-Reihenfolge; sie folgt den Tabs der App.
_MANUAL_SECTIONS: list[tuple[str, str]] = [
    ("Überblick & erste Schritte", """\
# Überblick

Diese App verwaltet deine **Yu-Gi-Oh!-Sammlung**, hilft beim **Deckbuilding**
und pflegt eine eigene **Kombo-Bibliothek**. Sie läuft eigenständig auf deinem
Rechner; die Kartendaten werden einmalig aus dem Internet geladen und danach
lokal gehalten — **danach arbeitet die App offline**.

## Die sieben Tabs

| Tab | Wofür |
|---|---|
| **Suche** | Karten finden, Details ansehen, in die Sammlung übernehmen |
| **Sammlung** | dein physischer Kartenbestand |
| **Deck** | Decks bauen, prüfen, importieren/exportieren, Kombo-Hilfe |
| **Spielfeld** | Decks testen — mit Regelwerk, Dummy-Gegner, Kombo-Recorder und Kombo-Begleiter |
| **Kombos** | Kombo-Linien dokumentieren (Bausteine, Rollen, Schritte) |
| **Regelwerk** | wie man Yu-Gi-Oh spielt: Phasen, Kartenarten, Beschwörungen, Effekte, Ketten, Kartentext lesen |
| **Handbuch** | diese Hilfe |

**Strg+1** bis **Strg+7** wechseln direkt zu den Tabs (in dieser
Reihenfolge), **F1** öffnet das Handbuch. Weitere Kürzel und die
Schriftgröße: Abschnitt **Ansicht & Tastaturkürzel**.

## Beim allerersten Start

Ist noch keine Kartendatenbank vorhanden, lädst du sie über das Menü
**Daten → Kartendaten aktualisieren…** herunter (braucht einmalig Internet).
Danach füllen sich Such-Filter und Listen automatisch.

> **Deine Daten sind getrennt von den Kartendaten.** Sammlung, Decks,
> Übersetzungen und Kombos bleiben bei jedem Karten- oder App-Update erhalten.
"""),

    ("Suche-Tab", """\
# Suche

Der Suche-Tab hat drei Spalten (frei per Trennbalken verschiebbar):
**Filter** links, **Trefferliste** in der Mitte, **Detailansicht** rechts.
Die Filter folgen dem **Aufbau einer Karte** — du suchst nach dem, was auf
der Karte steht.

## Suchfeld

Oben links. Es findet
- **Name und Kartentext** (deutsch oder englisch, der Wortanfang genügt),
- die **Kartennummer** (Passcode unten links auf der Karte, z. B. `14558127`),
- eine **Set-Nummer** (rechts unter dem Bild, z. B. `RA01-DE008` — deutsche
  und englische Codes, Groß-/Kleinschreibung egal; auch deine eigenen
  Drucke aus der Sammlung).

## Kartenart

Der Umschalter **Alle · Monster · Zauber · Falle** wählt die Kartenart.
Darunter erscheinen nur die Filter, die für diese Art etwas bedeuten:

- **Monster:**
  - **Monsterart** = Rahmenfarbe: Normal, Effekt, Ritual, Fusion, Synchro,
    Xyz, Pendel, Link. *Effekt* meint den orangen Rahmen — Synchro-Monster
    mit Effekt findest du unter *Synchro*.
  - **Eigenschaft** (LICHT, FINSTERNIS …) und **Merkmal** aus der Typzeile
    (Empfänger, Flipp, Zwilling, Spirit, Union, Toon).
  - **Typ** (Drache, Hexer …).
  - Wertebereiche für **Stufe/Rang**, **Link**, **Pendelskala**, **ATK** und
    **DEF**. „egal“ heißt kein Filter; `0` ist ein echter Wert (z. B. ATK 0).
- **Zauber:** das Symbol — Normal, Schnell, Permanent, Ausrüstung, Feld,
  Ritual.
- **Falle:** das Symbol — Normal, Permanent, Konter.

Die Filter-Knöpfe (**Chips**) schalten sich per Klick an und aus. Innerhalb
einer Gruppe gilt **oder** (Synchro *oder* Xyz), zwischen den Gruppen
**und** (Synchro *und* FINSTERNIS). Wechselst du die Kartenart, wirken die
ausgeblendeten Filter nicht — zurück bei *Monster* sind sie wieder da.

## Allgemein

- **Archetyp:** auswählen oder eintippen (Vorschläge erscheinen beim
  Tippen).
- **Wortlaut:** filtert nach dem, was der Kartentext *tut* — z. B.
  **Handtraps (heuristisch)** — genauer: Handeffekte im Gegnerzug (Monster,
  die einen Effekt aus der Hand als Schnelleffekt oder im Zug des Gegners
  einsetzen, und Fallen, die aus der Hand aktiviert werden dürfen — enthält
  alle klassischen Handtraps, aber auch Karten, die nicht stören),
  Schnelleffekte, Auslöse-/Zünd-/Dauereffekte, „wählt Ziele“, „annulliert“,
  hartes/weiches OPT, ohne OPT-Beschränkung, nicht normalbeschwörbar, mit
  Lock. Grundlage ist dieselbe Heuristik wie bei **Wortlaut ?** (englischer
  Kartentext); beim ersten Mal rechnet die App die Merkmale einmalig vor
  (etwa eine Sekunde), nach einem Kartendaten-Update erneut.
- **Besitz:** *in meiner Sammlung*, *nicht in meiner Sammlung*, *frei
  verfügbar* (du hast mehr Kopien, als deine eigenen Decks und die
  Wunschliste brauchen — dieselben Karten wie unter „Überschuss / Tausch“) oder
  *auf der Wunschliste*. Karten auf der Wunschliste tragen in der
  Trefferliste ein **★**.
- **Banliste:** Karten der **TCG-Banliste** — *verboten*, *limitiert*,
  *semi-limitiert* oder alle drei. In der Trefferliste stehen die Marken
  **⛔** (verboten), **①** (limitiert, 1 Kopie) und **②** (semi-limitiert,
  2 Kopien); im Detailbereich steht zusätzlich eine Zeile „TCG-Banliste: …“.
- **Filter zurücksetzen** stellt alles auf „egal“ (der Suchtext bleibt).

Jede Änderung sucht sofort neu.

## Trefferliste

- Je Karte eine Zeile: der Name und bei Monstern `[ATK … / DEF …]`
  (Link-Monster nur ATK). Ohne Suchtext nach Namen sortiert. Bei einer
  Textsuche kommen zuerst Karten, deren **Name** passt (exakt, beginnt mit
  dem Wort, enthält es), danach Treffer im Kartentext — „Ash“ findet so
  Aschenblüte vor „Priestess of the Ashened City“.
- Angezeigt werden höchstens 300 Treffer; gibt es mehr, steht unten
  „300+ Treffer – Suche eingrenzen“.
- Maus über dem Namen zeigt den englischen Namen.

## Detailansicht (rechts)

Zeigt Bild, Kartendaten und Kartentext der gewählten Karte — in der
Reihenfolge der Karte: **Eigenschaft** und **Stufe/Rang**, die **Typzeile**
(z. B. `[Drache/Synchro/Effekt]`), **ATK/DEF** bzw. **ATK/LINK** mit den
**Link-Pfeilen**, die **Pendelskala**, dann **Kartennummer**, in wie vielen
**Sets** die Karte erschien und der **Archetyp**. Fehlen Typzeile oder
Link-Pfeile (Kartendaten von vor diesem App-Stand), fragt die App beim Start
einmal, ob sie die Kartendaten aktualisieren soll. Das Bild wird beim ersten
Aufruf einmal lokal zwischengespeichert.

- **✎ DE** — eigene **deutsche Übersetzung** für Name und/oder Kartentext
  hinterlegen. Der aktuelle Wert steht grau im Feld; leere Felder lassen die
  Originaldaten unangetastet. Leerst du eine eigene Übersetzung wieder, fällt
  die Karte bis zum nächsten Kartendaten-Update auf Englisch zurück. Deine
  Übersetzungen überleben Kartendaten-Updates.
- **☆ / ★** — setzt die Karte auf die **Wunschliste** (★ = steht drauf,
  nochmal klicken entfernt sie). Der Bestand im Sammlungsfeld zeigt dann
  auch „Wunsch: n“. Das ★ erscheint auch hinter dem Namen in der
  Trefferliste, in der Sammlung und in den Deck-Zonen.
- **Sammlung → Hinzufügen** — legt die Karte in deinen Bestand (gleiche Drucke
  werden zusammengeführt, nicht dupliziert). Davor wählst du optional das
  **Set** (alle bekannten Drucke der Karte) und die **Sprache** (DE ist
  vorbelegt): Die Kartendaten kennen nur englische Set-Codes — bei Deutsch
  wird der Code passend umgeschrieben (`RA01-EN008` → `RA01-DE008`, alte
  Codes `PSV-E088` → `PSV-G088`). Wie viele Kopien du schon hast, steht im
  Titel der Box. Die **Seltenheit** übernimmt die App, wenn es die Karte im
  gewählten Set nur in einer gibt; bei mehreren fragt sie beim Hinzufügen
  nach („keine Angabe“ ist möglich, Abbrechen fügt nichts hinzu). Ändern
  kannst du sie später im Sammlung-Tab über „Drucke“.
- **Wortlaut ?** — zerlegt den Kartentext nach dem genormten Wortlaut:
  Bedingung, Kosten, Ziel, Auflösung und Einschränkungen farbig markiert,
  dazu die Effektart (Zünd-, Auslöse-, Schnell-, Dauereffekt …), die Art des
  „Einmal pro Spielzug“ und was „dann“, „und falls du dies tust“ oder
  „außerdem“ bedeuten. Jede Erklärung verlinkt das passende Kapitel im
  Regelwerk. Das ist eine **Lesehilfe** — keine Regelentscheidung.
- **Rulings (n)** — deine **eigenen Rulings** zur Karte (Text + Quelle,
  hinzufügen/bearbeiten/löschen) und Knöpfe zur **Konami-Datenbank**
  (offiziell, mit FAQ) und zu **Yugipedia**. Die App lädt selbst nichts aus
  dem Netz; deine Rulings überleben Kartendaten-Updates, stehen im
  KI-Deck-Export und zeigen sich auf dem Spielfeld als 📌 im Tooltip.
- **Wortlaut ?** und **Rulings** gibt es auch im Detail-Pop-up (Doppelklick
  in Sammlung und Deck, „Details…“ auf dem Spielfeld).
"""),

    ("Sammlung-Tab", """\
# Sammlung

Hier steht dein **physischer Kartenbestand** — was du tatsächlich besitzt.
**Jede Karte steht genau einmal in der Liste**, mit ihrer Gesamtmenge. Hast
du sie in mehreren Drucken (verschiedene Sets oder Sprachen), schlüsselt die
Spalte **Drucke** die Menge auf, z. B. `2× RA01-DE008 (DE, ScR) · 1×
MP22-EN257 (EN)`.

Die Liste ist in Gruppen geteilt: **Main-Deck-Monster**, **Extra-Deck-Monster**
(Fusion, Synchro, Xyz und Link, auch als Pendel), **Zauber**, **Fallen**.
Ritualmonster gehören ins Main Deck. Innerhalb jeder Gruppe stehen die Karten
**alphabetisch**: Groß- und Kleinschreibung zählen nicht, Ä/Ö/Ü stehen bei
A/O/U und ß bei ss („Übelschar…“ also bei U, nicht hinter Z). So sortiert die
App Kartennamen überall, auch in Decks, Kombos und Exporten; nur die Treffer
im Suche-Tab folgen bei einer Texteingabe der Relevanz.

- **Suchfeld:** findet Kartennamen (deutsch oder englisch), **Passcodes**
  (nur Ziffern), **Set-Nummern** (`RA01-DE008`) und **Set-Kürzel** (`RA01`;
  bei reinen Buchstaben mit Bindestrich, z. B. `LOB-`). Die Karte erscheint
  dann mit **allen** ihren Drucken. Mit **„auch Kartentext“** wird zusätzlich
  der Effekttext durchsucht.
- **Filter:** nach Klasse (alle Monster, Main-Deck-Monster, Extra-Deck-Monster,
  Zauber, Falle), Attribut und Archetyp eingrenzen. **Zurücksetzen** leert
  alle Filter auf einmal.
- **Nur unübersetzte** — zeigt nur Karten ohne deutsche Übersetzung. Solche
  Karten sind in der Tabelle **orange** markiert; die Zusammenfassung zählt sie.
- **Verwendung** (Auswahl oben neben der Zusammenfassung): *frei verfügbar*
  (mehr Kopien, als deine eigenen Decks und die Wunschliste brauchen — wie
  „Überschuss / Tausch“), *in eigenen Decks* oder *auf
  der Wunschliste*. Der Export folgt auch diesem Filter.
- **Menge** ändern: Doppelklick auf die Mengen-Zelle — direkt, solange die
  Karte nur einen Druck hat; bei mehreren Drucken öffnet sich stattdessen
  der Drucke-Dialog.
- **Drucke** bearbeiten: Doppelklick auf die Spalte **Drucke** öffnet einen
  Dialog mit allen Drucken der Karte. Dort änderst du je Druck **Set**
  (Auswahl aus den bekannten Drucken, eigener Code geht auch), **Sprache**
  (schreibt den Set-Code um), **Seltenheit** (die Seltenheiten, in denen es
  die Karte in diesem Set gibt, z. B. Secret Rare; in der Liste abgekürzt
  als ScR), **Menge**, **Edition** (1st, Unl, LE), **Zustand** (MT, NM, EX,
  GD, LP, PL, PO — eigener Text geht auch) und eine **Notiz**, fügst mit
  **+ Druck** weitere hinzu oder entfernst einzelne. Wird ein Druck dadurch
  zu einem, den es schon gibt, werden beide **zusammengeführt** (Mengen
  addiert, Notizen verbunden); die Notiz selbst führt nie zusammen.
- **Kartenbild:** Maus über den Kartennamen zeigt eine Vorschau,
  **Doppelklick** auf den Namen öffnet die Kartendetails (inkl. ✎ DE).
- **Exportieren…** — speichert die Sammlung als `.txt`, `.pdf`, Markdown
  (`.md`) oder **CSV für Excel** (`.csv`) — wie die Liste **eine Zeile je
  Karte** mit Gesamtmenge, Kartendaten, Drucken und Notizen. Die Sammlung wird
  **immer ohne Effekttexte** exportiert — die gibt es nur beim Deck-Export.
  Sind Filter aktiv, wird nur die gefilterte Ansicht exportiert, sonst die
  gesamte Sammlung.
- **Importieren…** — liest eine Sammlung aus einer **CSV-Datei** ein:
  am einfachsten der eigene CSV-Export (die Spalte „Drucke“ wird wieder in
  Set, Sprache, Seltenheit, Edition und Zustand zerlegt), aber auch eigene
  Listen. Erkannt werden Spalten wie **Anzahl/Menge**, **Passcode**,
  **Name** (deutsch oder englisch), **Set**, **Sprache**, **Seltenheit**,
  **Edition**, **Zustand**, **Notizen**; Trennzeichen `;` `,` oder Tab. Eine
  Vorschau zeigt, was erkannt wurde und welche Zeilen keiner Karte zugeordnet
  werden konnten. Dann wählst du **Hinzufügen** (Mengen werden addiert —
  einen eigenen Export so zweimal einzulesen verdoppelt also alles) oder
  **Ersetzen** (die Sammlung wird durch die Datei ersetzt; vorher wird die
  Datenbank als `yugioh.sqlite3.bak-vor-import` gesichert).
- **Listen ▾ → Sets…** — zeigt je Set, wie viele seiner Karten du besitzt (`45/79`,
  in Prozent). „Besitz“ zählt jede Karte des Sets, egal aus welchem Druck;
  **„Druck aus dem Set“** zählt nur Drucke, die du genau diesem Set
  zugeordnet hast, **„Seltenheiten“** die Paare aus Karte und Seltenheit,
  die du als Druck dieses Sets mit genau dieser Seltenheit erfasst hast
  (`3/58`). Die Spaltenköpfe sortieren. Ein Doppelklick auf ein Set
  filtert die Sammlung darauf. **Fehlende Karten…** listet die Karten des
  gewählten Sets, die du in keinem Druck besitzt (Set-Nummer, Name,
  Seltenheiten), und exportiert sie als `.txt`, `.pdf` oder `.csv` — etwa
  als Kaufliste; **Auf die Wunschliste** setzt die markierten Karten (ohne
  Auswahl: alle) je einmal auf die Wunschliste. Oben schaltest du mit
  **Zeigen:** auf *fehlende Seltenheiten* um: jede Seltenheit des Sets, die
  du nicht als Druck dieses Sets in genau dieser Seltenheit hast (Drucke
  ohne erfasste Seltenheit zählen nicht — Seltenheit über „Drucke“ oder
  beim Hinzufügen nachtragen). „Im Bestand“ zeigt, wie viele Kopien der
  Karte du schon in irgendeinem Druck hast. Auf die Wunschliste kommt die
  Karte dann mit einer Kopie mehr je gewählter Seltenheit, die
  Seltenheiten stehen in der Notiz; Export wie oben.
- **Listen ▾ → Wunschliste…** — Karten, die du haben willst. **Wunsch** ist
  die Menge, die du **insgesamt** besitzen willst; „Fehlt“ rechnet den
  Bestand dagegen. Menge und Notiz änderst du per Doppelklick, **+ Karte…**
  sucht eine Karte, **Erfüllte entfernen** räumt Wünsche ab, die du
  inzwischen besitzt, **Exportieren…** schreibt `.txt`, `.pdf` oder `.csv`.
  **Für Decks** zeigt, in welchen eigenen Decks die Karte steckt; die Auswahl
  **Deck:** oben zeigt nur die Wünsche für ein Deck (oder *ohne Deck*), und
  der Export übernimmt diese Auswahl — so wird daraus eine Kaufliste je Deck.
  Offene Wünsche erscheinen auch in der **Einkaufsliste** des Deck-Tabs.
  In der Sammlungstabelle steht hinter Wunschkarten ein **★**.
- **Listen ▾ → Überschuss / Tausch…** — Karten, von denen du **mehr** hast,
  als gebraucht wird: gebraucht sind die Kopien in allen eigenen Decks
  zusammen (Referenz-Decks zählen nicht), mindestens die Wunsch-Menge und
  mindestens **Immer behalten** (0–3 je Karte, z. B. 3 = ein Playset
  behalten). Je Karte steht, wofür der Rest gebraucht wird, und welche
  Drucke du hast — als Tausch- oder Verkaufsliste exportierbar
  (`.txt`/`.pdf`/`.csv`). **Abgeben…** nimmt nach einem Tausch oder Verkauf
  Kopien der markierten Karte aus der Sammlung — du wählst die Anzahl je
  Druck (bei nur einem Druck ist der Überschuss vorbelegt). Mehr als übrig
  abzugeben geht, der Dialog weist dann darauf hin.
- **Aktualisieren** — Liste neu laden.
- **Karte entfernen** — nimmt die markierte Karte mit allen
  Drucken aus dem Bestand (einzelne Drucke entfernst du im Drucke-Dialog).
- **Rechtsklick** auf eine Karte: **Details…**, **Drucke bearbeiten…**,
  **Auf die Wunschliste ☆** bzw. **Von der Wunschliste nehmen** und
  **Karte entfernen**.

Identische Drucke einer Karte (gleiches Set, gleiche Seltenheit, Sprache,
Edition und gleicher Zustand) werden **zusammengeführt** statt mehrfach
gelistet. Neue Karten kommen am einfachsten über den **Suche-Tab**
(„Hinzufügen") in die Sammlung.

> Die Sammlung ist die Grundlage für die Baubarkeits-Anzeigen in Deck- und
> Kombo-Tab („besitzt du schon / müsstest du holen").
"""),

    ("Deck-Tab", """\
# Deck

Oben die **Deck-Auswahl** mit **Neues Deck** und zwei Menüs, darunter die
drei Zonen **Main / Extra / Side** mit **einer** Knopfleiste, rechts die
**Kombo-Hilfe**.

## Decks verwalten

- **Neues Deck** legt ein Deck an. Das Menü **Deck ▾** enthält
  **Umbenennen…**, **Kopieren…** (eine Kopie mit allen Karten, Notizen und
  Side-Plänen — gut, um eine Variante auszuprobieren), **Importieren…**,
  **Exportieren…** und **Deck löschen…**; das Menü
  **Werkzeuge ▾** enthält **Korpus…**, **Vergleich…**,
  **Einkaufsliste…**, **Deck-Statistik…**, **Small-World-Brücken…**,
  **Aufdecken- & Verbannen-Rechner…** (alle siehe unten) und **Fehlende
  Karten auf die Wunschliste**: Karten, die dein Bestand für dieses Deck nicht deckt
  („⚠ fehlt n“), kommen mit der Menge Bestand + Fehlmenge auf die
  Wunschliste (bestehende Wünsche werden nur erhöht). Wunschkarten tragen
  in den Zonen ein **★**.
- **+ Karte hinzufügen** sucht eine Karte (Name oder Text) und legt sie ins
  Deck — Main oder Extra ergibt sich aus der Kartenart. **+ Side…** (oder
  **Strg+Klick** auf „+ Karte hinzufügen“) legt die gesuchte Karte ins Side
  Deck.
- Die übrigen Knöpfe wirken auf die **markierte Karte**, egal in welcher
  Zone (es ist immer nur eine Karte in einer Zone markiert):
  **−1 / +1** ändern die Kopienzahl, **Entfernen** (oder **Entf**) nimmt sie
  aus der Zone, **→ Side** schiebt eine Kopie ins Side Deck, bei einer
  Side-Karte heißt der Knopf **→ Deck** und schiebt sie zurück. Ohne
  markierte Karte sind die Knöpfe ausgegraut.
- **Ziehen & Ablegen:** Zieh eine Karte mit der Maus aus Main oder Extra ins
  Side Deck (oder zurück) — das verschiebt eine Kopie, mit gedrückter
  **Umschalt**-Taste alle Kopien. Zurück geht eine Side-Karte nur in ihre
  eigene Zone (Fusion/Synchro/Xyz/Link ins Extra, alles andere ins Main);
  zwischen Main und Extra lässt sich nichts ziehen.
- **Rechtsklick** auf eine Karte zeigt dieselben Aktionen wie die
  Knopfleiste (+1, −1, → Side/→ Deck, Entfernen) und **Details…**.
- Ein **leeres Side Deck** bleibt schmal, damit Main und Extra Platz haben.
- Maus über dem Kartennamen zeigt das **Kartenbild**, **Doppelklick** öffnet
  die Kartendetails.

**Automatik & Regeln:**

- Die **Zone** (Main oder Extra) wird automatisch aus dem Kartentyp bestimmt
  (Fusion/Synchro/Xyz/Link → Extra Deck).
- Die **3-Kopien-Regel** gilt über alle Zonen zusammen und wird erzwungen.
- **⚠ fehlt n** markiert Karten, für die dein Sammlungsbestand nicht reicht
  (Kopien in anderen Decks binden Bestand). Das ist nur ein **Hinweis** —
  Deckbuilding über den Bestand hinaus bleibt für geplante Käufe erlaubt.
- **TCG-Banliste:** Karten auf der Liste tragen in den Zonen **⛔** / **①** /
  **②** (Tooltip nennt den Status). Hat das Deck mehr Kopien als erlaubt —
  Main, Extra und Side zusammen —, steht das als **✗** in der Statuszeile
  (z. B. „Karte: 2 Kopien (Limitiert: 1)“), sonst „✓ Banliste (TCG)“. Auch
  das ist nur ein **Hinweis**: Decks für andere Formate oder ältere Listen
  bleiben möglich. Die Hebel-Analyse schlägt für limitierte Karten keine
  weitere Kopie vor. Ohne geladene Banliste entfällt die Prüfung.

## Import & Export

Beides steht im Menü **Deck ▾**.

- **Importieren…** liest `.ydk`-Dateien (das Standardformat; die Karten-ID
  ist der Passcode) und **Decklisten als `.txt`, Markdown (`.md`) oder
  `.pdf`** — die eigenen Deck-Exporte ebenso wie schlichte Listen aus dem
  Netz: Zeilen wie `3x Kartenname`, `3 Kartenname` oder `Kartenname x3`
  (deutscher oder englischer Name, auch der Passcode geht), optional mit
  Abschnitten *Main*, *Extra* und *Side*. Effekttexte, Notizen, Side-Pläne
  und Kombo-Linien eines Exports werden übersprungen; der Name aus der
  Zeile „Deck: …" wird vorgeschlagen. PDFs brauchen eine Textebene (ein
  eingescanntes Blatt geht nicht). Der Import erzwingt die 3-Kopien-Regel,
  sortiert Main/Extra korrekt und meldet unbekannte Passcodes bzw.
  Kartennamen im Bericht, statt abzubrechen.
- **Exportieren…** schreibt das Deck als `.ydk` (Passcodes, für YGOPro/
  EDOPro) oder **vollständig** als `.txt`, `.pdf`, Markdown (`.md`) bzw.
  **CSV für Excel** (`.csv`): jede Karte mit Menge, Typzeile, Archetyp,
  vollem Effekttext, Kombo-Rolle und eigenen Rulings; `.txt`/`.pdf`/`.md`
  enthalten zusätzlich Konsistenz und Kombo-Linien (die passen nicht in
  eine Tabelle). So kann z. B. ein KI-System das Deck ohne Nachschlagen
  beurteilen.
- **CSV** ist für deutsches Excel/LibreOffice eingestellt (Semikolon,
  UTF-8 mit BOM) und öffnet sich per Doppelklick mit korrekten Umlauten;
  mehrzeilige Effekttexte stehen in einer Zelle.

## Korpus… (Referenz-Decks)

Über **Werkzeuge ▾ → Korpus…** importierst du fremde Meta-Decklisten als Referenz. Sie
**binden keinen Bestand** und tauchen nicht in deiner Deck-Auswahl auf — sie
speisen nur die Vorschläge (siehe Kombo-Hilfe → Vorschläge). Tagge sie mit
**Quelle** und **Stand (Datum)**; neuere Listen werden höher gewichtet.

## Vergleich… (eigenes Deck oder Referenz-Liste)

**Werkzeuge ▾ → Vergleich…** stellt das aktive Deck kopiengenau einem zweiten
gegenüber, nach Differenz sortiert:

- **Eigenes Deck** (oben in der Auswahl) — z. B. ein Deck und seine Kopie aus
  **Deck ▾ → Kopieren…**: je **Main, Extra und Side Deck** getrennt, was in
  diesem Deck **mehr** ist und was im anderen. Eine Karte, die nur die Zone
  gewechselt hat (z. B. ins Side Deck), erscheint in beiden Zonen.
- **Referenz-Liste** (Korpus) — Main + Extra zusammen, Side außen vor: was
  die Referenz **mehr** hat und was **du mehr** hast.

## Einkaufsliste…

**Werkzeuge ▾ → Einkaufsliste…** zeigt, welche Karten dir fehlen, um **alle eigenen Decks
gleichzeitig** aus dem Bestand zu bauen (der Bedarf ist die Summe über alle
Decks; Referenz-Decks zählen nicht) und deine **Wunschliste** zu erfüllen
(Bedarf mindestens die Wunsch-Menge) — je Karte Fehlmenge, Bedarf, Bestand
und wofür sie gebraucht wird. Doppelklick öffnet die Kartendetails,
**Exportieren…** speichert die Liste als `.txt`, `.pdf`, `.md` oder
**CSV für Excel**. Aus dem Deck-Tab geöffnet ist das **aktuelle Deck**
schon gewählt; „(alle + Wunschliste)“ zeigt den Gesamtbedarf. Die Auswahl
**Deck:** zeigt nur, was **einem** Deck
fehlt — dieselben Zahlen wie „⚠ fehlt n“ im Deck-Tab (Kopien in anderen
eigenen Decks zählen als gebunden); Export und „Gekauft“ folgen der
Auswahl. **Gekauft** bucht die markierten Karten (Mehrfachauswahl
mit Strg/Umschalt) nach einer Rückfrage mit ihrer Fehlmenge in die
Sammlung — als Druck ohne Set; Set, Sprache und Seltenheit trägst du im
Sammlung-Tab über **Drucke** nach. Erfüllte Wünsche verschwinden dabei
automatisch aus der Liste.

## Deck-Statistik…

**Werkzeuge ▾ → Deck-Statistik…** zeigt die Zusammensetzung des Decks als
Balken — Kopien mitgezählt: Monster/Zauber/Fallen, die **Stufen-Kurve** der
Main-Deck-Monster, Eigenschaften, Typen, Zauber- und Fallenarten, Fusion/
Synchro/Xyz/Link im Extra Deck und die häufigsten **Archetypen**, dazu den
**Ø ATK** der Monster (Monster mit ATK „?“ zählen dabei nicht). **Bereich**
schaltet zwischen Main, Extra, Main + Extra und Side um.

## Small-World-Brücken…

**Werkzeuge ▾ → Small-World-Brücken…** sucht Brückenkarten für *Small
World*: Du zeigst ein Monster aus der Hand, nimmst eine **Brücke** aus dem
Deck, die mit ihm in **genau einer** Eigenschaft übereinstimmt (Typ,
Eigenschaft, Stufe, ATK oder DEF), und darüber das **Ziel**, das wiederum
mit der Brücke genau eine teilt. Hand und Ziel wählst du aus den
Main-Deck-Monstern oder per **Suchen…** aus allen Karten. Jede Brücke nennt,
welche Eigenschaft zu Hand und Ziel passt, wie oft sie im Deck liegt und ob
du sie besitzt. Ohne Häkchen bei „Nur Brücken aus dem Main Deck“ sucht die
App über alle Karten — gut, um eine fehlende Brücke zu finden. ATK/DEF „?“
zählt nie als Übereinstimmung; Extra-Deck-Monster gehen nicht.

## Aufdecken- & Verbannen-Rechner…

**Werkzeuge ▾ → Aufdecken- & Verbannen-Rechner…** beantwortet zwei Fragen
exakt (hypergeometrisch), mit dem aktuellen Deck vorbelegt — alle Werte
kannst du frei ändern:

- **Aufdecken oder ziehen:** Wie wahrscheinlich sind mindestens *k* deiner
  Zielkopien unter *n* aufgedeckten Karten? (z. B. *Pot of Prosperity* mit
  6, die Starthand mit 5/6.) Darunter steht die Verteilung „genau 0, 1, …“.
- **Verdeckt verbannen:** Wie wahrscheinlich bleibt mindestens eine
  Zielkopie im Stapel, wenn *b* Karten verdeckt verbannt werden? (z. B.
  *Pot of Desires* mit 10; für *Pot of Extravagance* als Stapel das Extra
  Deck eintragen.)

Zielkarten kreuzt du in der Liste an — ihre Kopien werden addiert.

## Kombo-Hilfe (rechte Box)

Ganz oben steht immer der **Kennzahlen-Kopf**: Kartenzahl im Main Deck,
**≥1 Starter** bei 5 und 6 Karten Starthand, **Banliste** (nur wenn eine
geladen ist) und **Bestand**. Was nicht passt, ist mit ⚠ hervorgehoben
(z. B. „⚠ fehlt 3“ oder „⚠ Banliste 1“); der Tooltip erklärt die Zahlen in
Alltagssprache, das „?“ springt in „Zahlen verstehen“.

Darunter drei Reiter: **Spielen** (Kombos, Fahrplan, Starthand),
**Verbessern** (Hebel, Vorschläge) und **Notizen**. In „Spielen“ und
„Verbessern“ schaltest du die Unterseite mit den Knöpfen unter dem Reiter um.
Die Unterseiten im Einzelnen:

- **Kombos** — Kombos nach Abdeckung im Deck, mit Bausteinen und Schritten.
  **Fehlende Bausteine ins Deck** ergänzt fehlende Karten; **Neue Kombo aus
  diesem Deck…** legt eine Kombo aus angekreuzten Deck-Karten an.
- **Fahrplan** — Karten je **Rolle** und **Linien zum Boss**; Doppelklick auf
  eine Linie öffnet die Kombo. Oben steht die **Konsistenz** (Wahrscheinlichkeit
  für Starter/Handtrap in der Starthand, Brick-Quote). Jede Linie zeigt ihre
  **Startbarkeit** (Wahrscheinlichkeit, mindestens einen als *Starter*
  eingestuften Baustein der Linie in der Starthand zu haben) und mit `↳n`
  ihre **Interruption-Branches** (Varianten) — eine Linie ohne Branches steht
  bei gegnerischer Störung ohne Plan B da. Details im Tooltip.
- **Vorschläge** — Kartenempfehlungen aus dem Synergie-Graphen samt
  **Begründung** (Tooltip). Doppelklick zeigt die Karte im Suche-Tab,
  **Ins Deck übernehmen** legt den gewählten Vorschlag ins Deck. Oben
  steht der **Engpass** — die Rolle mit den wenigsten Kopien in Main + Extra;
  passende Vorschläge stehen unter „Füllt die Lücke".
- **Starthand** — interaktiver Simulator: Karten ankreuzen (Wahrscheinlichkeit
  „alle zusammen" oder „mindestens eine") und Zufallshände ziehen, mit
  Rollen-/Brick-Verdikt. **Statistik…** zieht 10 000 Hände und zeigt, wie oft
  **mindestens eine Kombo-Linie startbar** ist (ein Starter-Baustein der Linie
  in der Hand), wie oft **Linie + Handtrap** zusammenkommen, wie viele Linien
  eine Hand im Schnitt öffnet (0 / 1 / 2 / 3+), jede Linie einzeln und ein
  paar **Beispiel-Bricks**. Die Zahl „mindestens eine Linie" wird zur
  Kontrolle auch exakt gerechnet.
- **Hebel** — Was-wäre-wenn je Main-Deck-Karte: Wie verändert **eine Kopie
  mehr oder weniger** die Starter-/Handtrap-Wahrscheinlichkeit? Sortiert
  danach, wo +1 am meisten bringt; ±1 verschiebt auch die Deckgröße, deshalb
  bewegen selbst Karten ohne Rolle die Werte. Klick auf eine Zeile zeigt die
  volle Aufschlüsselung (beide Handgrößen, +1 und −1, inkl. Brick). Liegt eine
  Karte über alle Zonen (inkl. Side) schon 3× im Deck, gibt es kein +1.
- **Notizen** — freie **Deck-Notizen** (speichern automatisch) und
  **Side-Pläne**: je Matchup legst du fest, welche Side-Deck-Karten **rein**
  und welche Main-/Extra-Karten **raus** gehen (**Neu…**, **Bearbeiten…** oder
  Doppelklick, **Löschen**). Die Prüfung warnt, wenn rein und raus nicht
  gleich viele sind, eine Karte fehlt oder das Main Deck danach nicht
  zwischen 40 und 60 liegt — sie blockiert nie. Ein ⚠ in der Liste zeigt
  solche Hinweise (Details im Tooltip). Notizen und Side-Pläne stehen auch
  im Text-/Markdown-Export des Decks; im Spielfeld spielst du mit
  **Üben ▾ → Side-Plan** das gesidete Deck.

**Deck ▾ → Kombo-Linien exportieren…** schreibt die Linien des Decks als
`.txt` oder `.pdf` — z. B. um sie einem erfahrenen Spieler zum Drüberschauen
zu geben.
"""),

    ("Spielfeld-Tab", """\
# Spielfeld

Deck wählen, Starthand ziehen und Linien durchspielen — frei als
Sandkasten oder mit **Regelwerk** und einem **Dummy-Gegner**. Der
Spielzustand selbst wird nicht gespeichert; **Neue Starthand** beginnt von
vorn. Dauerhaft bleibt nur, was du mit dem **Kombo-Recorder** (siehe unten)
ausdrücklich als Kombo speicherst.

Im Menü **Üben ▾** findest du den **Kombo-Begleiter** und **Side-Plan**
(siehe unten) sowie **Zieh-Chancen…**: je Karte, die noch im Deck liegt, die
Chance, sie in den nächsten 1–10 Zügen zu ziehen; markierst du mehrere
Zeilen, steht darunter die Chance auf mindestens eine davon. Gerechnet wird
nur aus den **Kopienzahlen** des Restdecks — die gemischte Reihenfolge
verrät die Anzeige nicht.

Das Brett **passt sich der Fenstergröße an**: Karten und Zonen werden so
groß, dass Brett und Hand ohne Scrollen sichtbar sind; die Reihen des
Gegners sind etwas kleiner. Blendest du die Gegnerseite aus, werden deine
Karten größer. Erst bei sehr kleinem Fenster wird gescrollt.

## Zug, Phasen und Lebenspunkte

Die Leiste unter der Werkzeugleiste zeigt **Zug** und **Phase** (Draw,
Standby, Main 1, Battle, Main 2, End). Eine Phase anklicken springt dorthin,
**Nächste Phase ▸** geht einen Schritt weiter. **Zug beenden** übergibt an
den Gegner, **Gegnerzug beenden** beginnt deinen nächsten Zug — mit
automatischem Ziehen in der Draw Phase. Mit **5 (First)** beginnst du in
Zug 1, mit **6 (Second)** bist du Zweiter (Zug 2).

Rechts stehen die **Lebenspunkte** beider Spieler (**± LP** für Effekt-
Schaden oder -Gewinne) und das **Protokoll** mit Zugwechseln, Kämpfen und
Regel-Hinweisen. Ein **Doppelklick** auf eine Protokollzeile öffnet das
passende Kapitel im **Regelwerk**-Tab.

## Regelwerk: aus · warnen · erzwingen

Das Auswahlfeld rechts in der Phasenleiste schaltet das Regelwerk (die
Wahl bleibt über App-Neustarts erhalten):

- **Regeln aus** — freier Sandkasten wie früher, keine Rückfragen.
- **Regeln: warnen** (Standard) — Verstöße landen als ⚠ im Protokoll, die
  Aktion passiert trotzdem.
- **Regeln: erzwingen** — bei einem Verstoß fragt die App nach. Mit **Ja**
  führst du die Aktion trotzdem aus („per Effekt erlaubt“), mit **Nein**
  wird sie abgelehnt.

Geprüft wird die **allgemeine Spielmechanik** — nie Kartentexte:

- **Normalbeschwörung/Setzen**: einmal pro Zug in der Main Phase
  (**+1 Normalbeschwörung** gewährt eine zusätzliche per Effekt), ab Stufe 5
  mit Tribut-Auswahl (5–6: 1 Tribut, ab 7: 2 Tribute). Ritual- und Extra-
  Deck-Monster können nicht normalbeschworen werden; Ritualmonster haben
  eine eigene **Ritualbeschwörung** mit Tribut-Auswahl (Stufensumme).
- **Extra Deck**: Beim Ablegen fragt die App nach der Beschwörungsart und
  lässt dich die **Materialien** ankreuzen — mit Live-Prüfung:
  Synchro = genau 1 Empfänger + Stufensumme, Xyz = mindestens 2 Monster
  gleicher Stufe (sie bleiben als Xyz-Material **unter** dem Monster),
  Link = Anzahl passend zum Link-Wert (Link-Monster zählen als 1 oder mit
  ihrem Link-Wert), Fusion = mindestens 2 Materialien (auch aus der Hand).
  Materialien gehen danach automatisch in den Friedhof.
- **Zonen** (Master Rule 2020): Extra-Monsterzonen nur für Monster aus dem
  Extra Deck und nur eine pro Spieler; **Link-Monster aus dem Extra Deck**
  brauchen eine Extra-Monsterzone oder eine Zone, auf die ein **Link-Pfeil**
  zeigt (Fusion/Synchro/Xyz dürfen in jede freie Zone). Gültige Zielzonen leuchten gold, sobald du ein
  Extra-Deck-Monster aufnimmst.
- **Zauber und Fallen**: Zauber nur im eigenen Zug (normale nur in der Main
  Phase, Schnellzauber jederzeit im eigenen Zug), **Fallen erst setzen**
  und frühestens im nächsten Zug aktivieren (gesetzte Schnellzauber
  ebenso). Feldzauber gehören in die Feldzone — ein neuer ersetzt den alten.
  Pendelmonster als Skala nur in die äußeren Zauber-/Fallenzonen.
- **Positionen**: einmal pro Zug, nicht im Zug der Beschwörung; Link-
  Monster nie in Verteidigung. Verdeckte Monster per **Flippbeschwörung**.
- **Kampf**: nur in der eigenen Battle Phase, nicht im ersten Zug des
  Duells, jedes Monster einmal; direkt nur, wenn der Gegner keine Monster
  hat. Die **Schadensberechnung** läuft automatisch (zerstörte Monster in
  den Friedhof ihres Besitzers, Kampfschaden auf die LP).
- **Handlimit**: Wer mit mehr als 6 Karten den Zug beendet, wählt Karten
  zum Abwerfen.

> **Ehrliche Grenze:** Karteneffekte kennt die App nicht — ob eine Karte
> „nicht als Normalbeschwörung“ gerufen werden darf, Materialien eines
> bestimmten Typs braucht oder eine Ausnahme erlaubt, steht im Kartentext.
> Deshalb gibt es im Modus *erzwingen* immer das „Trotzdem ausführen“.
> Pendelbeschwörungen und Gegner-Monster in der Extra-Monsterzone werden
> nicht simuliert, der Gegner spielt keine eigenen Züge. Fehlen Link-Pfeile
> (Kartendaten älter als diese Version), weist das Protokoll darauf hin —
> **Daten → Kartendaten aktualisieren…** lädt sie nach.

## Gegner und Spielmarken

- **Gegner-Karte…** sucht eine beliebige Karte und legt sie auf die
  Gegnerseite (offen/verdeckt) — oder aktiviert sie **aus der Hand**
  (Handtrap direkt in den Gegner-Friedhof, im Recorder als `Eff X (opp)`).
  So spielst du Unterbrechungen wie Ash Blossom durch und hast Ziele für
  Angriffe. Gegner-Karten lassen sich wie eigene verschieben, drehen,
  zerstören (→ Gegner-Friedhof) oder entfernen; ihre Link-Pfeile stehen
  aus deiner Sicht auf dem Kopf.
- **Spielmarke…** erzeugt Spielmarken (Tokens) mit Name, Stufe, ATK/DEF —
  für dich oder den Gegner. Verlassen sie das Feld, verschwinden sie.
- **Gegnerseite zeigen** blendet die obere Hälfte aus, wenn du nur
  goldfishen willst.

## Karten bewegen

- **Linksklick** auf eine Karte (Hand oder Feld) nimmt sie auf (Gold-Rahmen),
  ein Klick auf eine freie Zone legt sie dort ab. Erneuter Klick auf die
  Karte legt sie zurück.
- Mit Regelwerk fragt ein kleines Menü beim Ablegen nach der Art:
  **Normalbeschwörung / Setzen / Spezialbeschwörung (Effekt)** für Monster,
  **Aktivieren / Setzen** für Zauber und Fallen, die Beschwörungsart für
  Extra-Deck-Monster.
- **Rechtsklick** öffnet das Kontextmenü: offen/verdeckt (mit Regeln:
  Flippbeschwörung bzw. Aktivieren), ATK/DEF, **Angreifen…**,
  **Xyz-Material abhängen…**, **Zählmarke ±1**, **Werte ändern…** (ATK/DEF/
  Stufe durch Effekte — veränderte Werte erscheinen gold in der Werte-Leiste
  und zählen im Kampf und bei Materialprüfungen), → Hand / Friedhof /
  Verbannt / Deck (oben), Details. Extra-Deck-Monster gehen stattdessen
  **→ Extra-Deck** zurück (nie in Hand oder Main Deck). Verdeckt/DEF,
  Zählmarken und Werte-Änderungen gelten nur auf dem Feld und werden beim
  Verlassen zurückgesetzt; Xyz-Material fällt dabei in den Friedhof.
- **Klick auf das Deck** zieht eine Karte.

## Stapel (Deck / Extra / Friedhof / Verbannt)

Ein Klick auf einen Stapel öffnet seine Liste. Jede Karte kann direkt ans
Ziel: **Auf die Hand**, **Aufnehmen** (in die Hand + angewählt — der nächste
Zonen-Klick legt sie ab, z. B. für Spezialbeschwörungen aus dem Extra-Deck),
**→ Friedhof** oder **→ Verbannt**. Nach **Deck durchsuchen…** wird
automatisch gemischt.

## Deck-Top ansehen

**Top ansehen…** blättert die obersten N Karten (oberste zuerst) — für
Excavate- und Mill-Effekte. Jede Karte einzeln **auf die Hand**, in den
**Friedhof**, ins **Verbannt** oder **nach unten** legen; der Rest geht in
unveränderter Reihenfolge zurück auf das Deck.

## Rückgängig

**↶ Rückgängig** (oder **Strg+Z**) nimmt die letzte Aktion zurück — Ziehen,
Ablegen, Stapel-Aktionen, Zustandswechsel, auch das Mischen. **Neue
Starthand** leert den Verlauf.

## Kombo aufzeichnen

**● Aufzeichnen** protokolliert ab jetzt jeden Zug als Kombo-Schritt in
Notation (`NS`/`SS`/`Act`/`Set`/`Add`/`Send`/`Mill`/…). **Mit Regelwerk**
steht die Beschwörungsart fest (`NS`, `Set`, `Flip`, `SS`) und Extra-Deck-
Beschwörungen werden zu Formeln wie
`Synchro: Soul (3) + Bone (4) -> Crimson Blade (7)`. **Ohne Regelwerk**
gilt die Heuristik: die **erste** Beschwörung aus der Hand wird `NS`, alle
weiteren `SS`; Karten,
die du aus einem Stapel **aufnimmst** und ablegst, werden `SS <X> (ED/GY/…)`;
das Aufdecken einer gesetzten Zauber/Falle wird `Act`. Drehst du eine eben
abgelegte Karte gleich auf **verdeckt**, wird daraus `Set`. **Rückgängig**
nimmt auch protokollierte Schritte zurück. Ein Deckwechsel oder eine neue
Starthand fragt nach, bevor eine laufende Aufzeichnung verworfen wird.

**■ Speichern…** legt die Aufzeichnung als **Kombo** an: mit den benutzten
Karten als Bausteinen, dem Spielfeld-Deck als **Heimat-Deck** (dadurch
erscheint sie sofort in der Kombo-Hilfe des Deck-Tabs), einem
**Boss-Vorschlag** (letzte Extra-Deck-Beschwörung) und `Start:`/`End:` in
den Notizen. Danach springt die App in den Kombos-Tab. Die Baustein-Mengen
sind auf die Kopien im Deck begrenzt.

> Das Protokoll ist ein **Entwurf**: Es hält fest, *was sich bewegt hat* —
> welcher **Effekt** eine Suche oder Beschwörung ausgelöst hat, weißt nur
> du. Ergänze im Kombos-Tab die `Eff`-Ursachen (ohne Regelwerk auch die
> Synchro-Formeln); die beratende Prüfung zeigt, wo noch etwas fehlt.
> Spielmarken und Gegner-Karten werden nie zu Bausteinen.

## Kombo üben (Begleiter)

**Üben ▾ → Kombo üben…** (oder **Im Spielfeld üben** im Kombos-Tab) wählt
eine gespeicherte Kombo. Danach legst du fest, welche **Bausteine in die
Starthand** kommen — vorbelegt sind die als *Starter* eingestuften, ohne
Rollen die Karten aus der `Start:`-Notiz. Der Rest der Hand wird auf Wunsch
zufällig aufgefüllt, das Deck gemischt.

Rechts erscheinen die **Schritte** der Kombo: der aktuelle gold, mit
**◀ / ▶** (oder **Strg+← / Strg+→**) gehst du weiter. Karten, deren Name im
aktuellen Schritt steht, haben auf Brett und Hand einen **gestrichelten
Goldrand**; darunter steht, **wo** sie gerade liegen (Hand, Feld, GY, Deck …).
**Die Züge machst du selbst** — der Begleiter prüft nicht, ob du dem Schritt
folgst. Kurznamen („Soul") erkennt die Markierung nicht, nur volle deutsche
oder englische Kartennamen. **Neue Starthand** teilt dieselbe Starthand neu
aus; **Beenden** oder ein Deckwechsel schließt den Begleiter.

## Mit Side-Plan spielen

**Üben ▾ → Side-Plan** wählt einen Side-Plan des Decks (angelegt im Deck-Tab,
Reiter **Notizen**). Die nächste Starthand kommt dann aus dem Deck **nach dem
Siden**; das Protokoll nennt den Plan. „ohne" spielt wieder das normale Deck,
ein Deckwechsel setzt die Wahl zurück.
"""),

    ("Kombos-Tab", """\
# Kombos

Die **Kombo-Bibliothek** ist das Herz der App: Hier dokumentierst du Spiel-
Linien. Sie liefern Guides, den Deck-Fahrplan **und** die Kartenvorschläge.

Links die Kombo-Liste (mit **Deck-Filter** und **Suchfeld**), rechts der
Editor. Die Suche findet Kombos über Name, Archetyp oder einen **Baustein**
(deutscher oder englischer Kartenname, Groß/Klein egal); passt eine Variante,
erscheint ihre Hauptlinie.

## Varianten (Interruption-Branches)

Eine **Variante** beschreibt, wie eine Hauptlinie bei gegnerischer Störung
weitergeht. **Neue Variante…** legt eine an; über **Variante von** hängst du
eine bestehende Kombo unter eine Hauptlinie. Varianten stehen eingerückt
(`↳`) unter ihrer Hauptlinie. Die Struktur ist bewusst **zweistufig**, und nur
Hauptlinien zählen in Abdeckung, Fahrplan und Vorschlägen.

## Kopfdaten

- **Name / Archetyp** — frei.
- **Heimat-Deck** — optionale Verknüpfung/Filter, **kein Besitz**: jede Kombo
  bleibt gegen jedes Deck abgleichbar.
- **Boss** — das Zielmonster der Linie, gewählt aus den Bausteinen.
- **Notizen** — Rahmendaten der Linie: `Start:` (benötigte Hand-/Feldkarten)
  und `End:` (Endboard). Diese gehören in die Notizen, **nicht** in die Schritte.

## Bausteine

Die Karten der Kombo. **+ Baustein…** sucht und fügt direkt hinzu (kein
Tab-Wechsel); **−1 / +1 / Entfernen** ändern die Anzahl. Über **Rolle** stufst
du den markierten Baustein ein: *Starter / Extender / Payoff / Handtrap*. Die
Rolle gilt **je Kombo**, nicht global für die Karte.

Die Box **„Mit deiner Sammlung"** zeigt, welche Bausteine du schon besitzt und
welche fehlen.

## Schritte & Notation

Im Schritte-Editor steht **eine Zeile pro Schritt**. Darüber liegt die
dauerhafte **Notations-Leiste**: ein Klick auf ein Token (`NS`, `SS`, `Act`,
`Eff1`, `Add`, `Send`, `Banish`, `→`, `[Req:]`, `| Lock:`) fügt es an der
Cursor-Position ein — nur die **Kartennamen** tippst du selbst. Der Button
**Notation…** öffnet die ausführliche Syntax-Referenz.

Eine beratende **Prüfung** warnt unter dem Editor, wenn ein Schritt von der
Notation abweicht — sie **blockiert nie**.

**Durchspielen…** zeigt die Schritte einzeln: der aktuelle Schritt gold,
erledigte normal, kommende abgeblendet (Pfeiltasten oder Buttons). Darunter
stehen die **Bilder der Karten**, die der aktuelle Schritt nennt — erkannt
werden die Bausteine der Kombo an ihrem deutschen oder englischen Namen, in
der Reihenfolge des Schritts. Doppelklick auf ein Bild zeigt die Details.
**Im Spielfeld üben** wechselt ins Spielfeld (mit dem Heimat-Deck der Kombo)
und startet den **Kombo-Begleiter**: Bausteine in die Starthand, Schritte
neben dem Brett.

> **Auto-Speichern:** Name, Archetyp, Notizen und Schritte werden kurz nach der
> Eingabe automatisch gesichert (und immer vor einem Wechsel). Rollen, Boss und
> Heimat-Deck speichern sofort.

Die genaue Syntax findest du im Abschnitt **Kombo-Notation**.
"""),

    ("Kombo-Notation", NOTATION_MD),

    ("Regelwerk-Tab", """\
# Regelwerk

Der Tab **Regelwerk** erklärt, **wie man Yu-Gi-Oh spielt** — auf Deutsch mit
den englischen Fachbegriffen: Spielziel & Deckbau, Spielfeld & Zonen, Zug &
Phasen, Kartenarten, Beschwörungsarten, Positionen & Kampf, Effektarten,
Ketten & Zauberschnelligkeit, **Kartentext lesen**, ein Glossar Deutsch ↔
Englisch und allgemeine Rulings.

- **Suchfeld** über der Kapitelliste: filtert die Kapitel (Groß-/
  Kleinschreibung egal) und markiert die erste Fundstelle.
- **Sprünge hierher:** Links in der **Wortlaut**-Lesehilfe und ein
  **Doppelklick auf eine Zeile im Spielfeld-Protokoll** (z. B. eine
  ⚠-Warnung) öffnen das passende Kapitel.
- **Kartenlinks:** Beispielkarten im Text (Ash Blossom, Infinite
  Impermanence …) sind anklickbar und öffnen die Kartendetails — mit
  **Wortlaut ?** und **Rulings**.

Stand ist die Master Rule (April 2020); bei Widersprüchen gilt das
offizielle Regelheft.
"""),

    ("Daten & Updates", """\
# Daten & Updates

Alles über das Menü **„Daten"**.

## Kartendaten

- **Auf Updates prüfen** — günstige Abfrage, ob eine neuere Kartendatenbank
  vorliegt. Sind die Daten aktuell, steht das kurz unten in der
  **Statusleiste**; rechts unten steht immer der Stand der Kartendaten
  (Version und Anzahl Karten).
- **Kartendaten aktualisieren…** — lädt die Daten neu (braucht Internet). Läuft
  im Hintergrund, legt vorher eine `.bak`-Sicherung an und aktualisiert Karten
  per UPSERT — **deine Sammlung, Decks und Kombos bleiben unangetastet**.
  Die aktuelle **TCG-Banliste** kommt dabei automatisch mit.
- **TCG-Banliste…** — alle verbotenen, limitierten und semi-limitierten
  Karten mit Stand (Abrufdatum), deinem Bestand und den eigenen Decks, in
  denen sie stecken (⚠ = mehr Kopien als erlaubt). Filter nach Text, Status
  oder „in eigenen Decks“; Doppelklick zeigt die Karte. **Jetzt
  aktualisieren** lädt die Liste neu.
- **Banliste aktualisieren (TCG)** — lädt **nur** die Banliste (etwa 0,5 MB
  statt der ganzen Kartendaten), z. B. nach einer neuen Liste von Konami.
  Die Statusleiste meldet, wie viele Karten neu, geändert oder entfernt
  sind. Bei einer leeren oder unvollständigen Antwort bleibt die alte Liste.
  Gilt nur für das **TCG**, nicht für die OCG.

## App-Version

- **Auf neue App-Version prüfen** — fragt bei GitHub nach einer neueren App
  (ist deine Version aktuell, meldet das die Statusleiste).
  Es gibt **keinen Auto-Updater**: Bei einer neuen Version erscheint ein Hinweis
  mit Link zur Download-Seite. Zum Aktualisieren den alten App-Ordner durch den
  neuen ersetzen — deine Daten bleiben erhalten (beim ersten Start einer neuen
  Version wird die Datenbank zusätzlich gesichert).

Die App prüft beim Start still auf neue Versionen; ohne Internet bleibt das
einfach unsichtbar.

## Sichern & Wiederherstellen

- **Benutzerdaten sichern…** schreibt alles in **eine Datei** (`.sqlite3`):
  Sammlung, Decks mit Notizen und Side-Plänen, Kombos, Rulings und eigene
  Übersetzungen — die Kartendaten reisen mit, damit die Sicherung für sich
  allein funktioniert. Gut vor größeren Umbauten oder zum Umzug auf einen
  anderen Rechner.
- **Sicherung wiederherstellen…** zeigt zuerst, was in der Sicherung steckt
  und was jetzt da ist, und fragt nach. Dann **ersetzt** die Sicherung die
  aktuellen Daten; der bisherige Stand bleibt als
  `yugioh.sqlite3.bak-vor-wiederherstellung` daneben liegen. Ältere
  Sicherungen werden beim Wiederherstellen auf den aktuellen Stand gebracht.
  Die Kartendaten stammen danach aus der Sicherung — bei Bedarf einmal
  **Kartendaten aktualisieren…**.
- **Automatisch sichern (wöchentlich)** — eingeschaltet (Standard) legt die
  App beim Start höchstens einmal pro Woche eine Sicherung
  `auto-JJJJ-MM-TT.sqlite3` im Ordner **Sicherungen** neben der Datenbank an
  und behält die letzten fünf; ältere automatische Sicherungen werden
  gelöscht, eigene Dateien in dem Ordner nie. **Sicherungsordner öffnen**
  zeigt den Ordner; eine automatische Sicherung stellst du wie jede andere
  über **Sicherung wiederherstellen…** zurück.
"""),

    ("Ansicht & Tastaturkürzel", """\
# Ansicht & Tastaturkürzel

## Schriftgröße

Im Menü **Ansicht → Schriftgröße** stellst du die Schrift der ganzen App
ein: **Klein (90 %)**, **Normal (100 %)**, **Groß (115 %)** oder
**Sehr groß (130 %)**. Die Wahl gilt sofort und bleibt für den nächsten
Start gespeichert. Mit größerer Schrift braucht das Fenster etwas mehr
Platz; das Spielfeld passt seine Karten automatisch an.

## Statusleiste

Unten links erscheinen kurze Bestätigungen, z. B. **„Deck exportiert nach
…“** oder **„Die Kartendaten sind aktuell“**, und verschwinden nach ein
paar Sekunden von selbst. Unten rechts steht der **Stand der Kartendaten**
(Version und Anzahl Karten). Warnungen und Rückfragen kommen weiterhin als
Dialog.

## Tastaturkürzel

| Kürzel | Wirkung |
|---|---|
| **Strg+1 … Strg+7** | Tab wechseln (Suche, Sammlung, Deck, Spielfeld, Kombos, Regelwerk, Handbuch) |
| **Strg+F** | ins Suchfeld des aktiven Tabs (Suche, Sammlung, Kombos, Regelwerk, Handbuch) |
| **Strg+K** | Befehle suchen: jede Aktion aus Menüs und „▾“-Knöpfen, wichtige Knöpfe, Tab-Wechsel und Kartennamen in einem Suchfeld |
| **F1** | Handbuch öffnen |
| **Strg++ / Strg+−** | Schrift größer / kleiner |
| **Strg+0** | Schrift zurück auf Normal |
| **Entf** | markierte Karte entfernen: Deck-Zone, Sammlung (mit Rückfrage), Kombo-Baustein |
| **Strg+Z** | im Spielfeld die letzte Aktion rückgängig machen |
| **← / →** | beim Durchspielen einer Kombo Schritt zurück / vor |
| **Strg+← / Strg+→** | im Spielfeld: Kombo-Begleiter Schritt zurück / vor |

**Strg+K** (auch **Ansicht → Befehle suchen…**) öffnet ein Suchfeld: Tippe
ein paar Buchstaben („statistik“, „wunsch“, „ziehen“, einen Kartennamen),
wähle mit ↑/↓ und bestätige mit **Enter**. Die App wechselt dabei in den
passenden Tab — z. B. wirkt „Deck-Statistik…“ auf das im Deck-Tab gewählte
Deck. Ausgegraute Menüpunkte erscheinen nicht.

**Entf** wirkt nur, wenn die Liste oder Tabelle selbst den Fokus hat —
während du in der Sammlung gerade eine Menge eintippst, löscht Entf nur
Ziffern.
"""),

    ("Zahlen verstehen", """\
# Zahlen verstehen

Die App zeigt an vielen Stellen Prozentwerte. Hier steht, was sie bedeuten
und wie sie zustande kommen. Ein **?** neben einer Kennzahl springt direkt
in den passenden Abschnitt; der Tooltip über einer Zahl sagt dasselbe in
einem Satz („In etwa 68 von 100 Starthänden …“).

## So rechnet die App

Fast alle Werte sind **exakt gerechnet**, nicht geschätzt: Ein Deck ist ein
Stapel ohne Zurücklegen, also gilt die *hypergeometrische Verteilung* — die
Mathematik hinter „Wie wahrscheinlich ziehe ich mindestens eine von meinen
3 Kopien unter 5 Karten aus 40?“. **84 %** heißt: In etwa 84 von 100
Starthänden passiert es, in 16 nicht. Auch 95 % ist also gut jede zwanzigste
Hand **nicht** — rechne mit dem Rest.

Nur die **Starthand-Statistik** zieht zufällige Hände (10 000 Stück); ihre
Werte schwanken deshalb beim Neuziehen um wenige Zehntelprozent.

## Starter, Handtrap, Brick

Im Kennzahlen-Kopf der Kombo-Hilfe (kurz) und unter **Spielen → Fahrplan**
(Deck-Tab, ausführlich):

- **≥1 Starter** — Anteil der Starthände mit mindestens einer Karte, die du
  in einer Kombo als **Starter** eingestuft hast. Hand 5 = du beginnst,
  Hand 6 = du bist Zweiter.
- **≥1 Handtrap** — dasselbe für Karten mit der Rolle **Handtrap**.
- **Brick** — Starthand **ohne** Starter: 100 % minus Starter-Wert.

Die Werte hängen nur davon ab, wie viele Kopien mit der Rolle im **Main
Deck** liegen und wie groß es ist. Eine Karte zählt je Rolle einmal, auch
wenn mehrere Kombos ihr dieselbe Rolle geben. Ohne Rollen gibt es keine
Zahl — stufe die Bausteine im Kombos-Tab ein.

## Startbarkeit einer Linie

Unter **Linien zum Boss** steht hinter der Abdeckung (z. B. `4/5`) ein
Prozentwert: der Anteil der Starthände (5 Karten), in denen mindestens
**ein Starter-Baustein genau dieser Linie** liegt. Der Tooltip nennt auch
den Wert für 6 Karten und wie viele Starter-Kopien die Linie hat. Zwei
Linien mit denselben Startern haben denselben Wert.

## Starthand-Simulator

Unter **Spielen → Starthand** kreuzt du Karten an:

- **alle zusammen** — Anteil der Starthände, in denen von **jeder**
  angekreuzten Karte mindestens eine Kopie liegt (z. B. „Starter + Extender“).
- **mindestens eine** — Anteil der Hände mit **irgendeiner** davon.

„5er“ und „6er“ sind die beiden Handgrößen.

## Starthand-Statistik

**Statistik…** zieht 10 000 zufällige Hände und zählt, wie oft mindestens
eine Kombo-Linie **startbar** ist (ein Starter-Baustein der Linie in der
Hand), wie oft **Linie + Handtrap** zusammenkommen und wie viele Linien eine
Hand öffnet. Die Zeile „exakt gerechnet“ ist die Kontrolle ohne Zufall.

## Hebel: eine Kopie mehr oder weniger

**Verbessern → Hebel** rechnet für jede Main-Deck-Karte durch, wie sich der
Starter- oder Handtrap-Wert ändert, wenn du **eine Kopie mehr** (+1) oder
**weniger** (−1) spielst. „Starter 80,1 % → 83,4 %“ heißt: Mit der dritten
Kopie hättest du in etwa 3 von 100 Starthänden mehr einen Starter. Auch
Karten ohne Rolle bewegen die Werte, weil sich die Deckgröße ändert — eine
Karte mehr verdünnt das Deck.

## Aufdecken & Verbannen

Der **Aufdecken- & Verbannen-Rechner** (Deck-Tab, Werkzeuge ▾):

- **Aufdecken oder ziehen** — Anteil der Fälle, in denen unter *n*
  aufgedeckten Karten mindestens *k* deiner Zielkopien sind. „genau 0“,
  „genau 1“ … zeigen die ganze Verteilung.
- **Verdeckt verbannen** — Anteil der Fälle, in denen nach dem Verbannen von
  *b* zufälligen verdeckten Karten noch mindestens eine Zielkopie im Stapel
  liegt. „alle Zielkopien verbannt“ ist der Rest.

## Zieh-Chancen im Spielfeld

**Üben ▾ → Zieh-Chancen…** zeigt je Karte im Restdeck den Anteil der Fälle,
in denen sie in den nächsten *n* Zügen auf die Hand kommt. Gerechnet wird
nur aus den **Kopienzahlen** — wie im echten Spiel kennst du die Reihenfolge
nicht. Mehrere markierte Zeilen: Chance auf **mindestens eine** davon.
"""),

    ("Konzepte & Prinzipien", """\
# Konzepte & Prinzipien

Hintergrund, warum die App sich so verhält:

- **Offline & eigenständig.** Nach dem einmaligen Laden der Kartendaten braucht
  die App kein Internet (außer für Updates).
- **Referenzdaten vs. Benutzerdaten.** Karten sind Referenz; Sammlung, Decks,
  Übersetzungen und Kombos sind deine Daten. Diese Trennung erlaubt gefahrlose
  Karten-Updates.
- **Hinweisen statt blockieren.** Bestands-Warnungen im Deck, die Notations-
  Prüfung in Kombos und die Sammlungs-Abgleiche **warnen nur** — du behältst
  die Kontrolle (z. B. für geplante Käufe).
- **Erklärbar statt opak.** Kartenvorschläge tragen immer ihre Begründung. Die
  App liefert Struktur und Mathematik rund um deine Kombos — sie **löst nicht
  das Spiel** und leitet keine Kombos aus dem Kartentext her.
- **Du lieferst die Daten.** Kombos und Referenz-Decks pflegst du selbst; die
  App scrapt nichts.
"""),
]


class ManualDialog(QDialog):
    """Handbuch als eigenes, nicht-modales Fenster -- fuer „?“-Spruenge aus
    einem modalen Dialog, waehrend dem das Hauptfenster gesperrt ist. Kind
    des modalen Dialogs, darum bedienbar; schliesst sich mit ihm."""

    def __init__(self, topic: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Handbuch")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = HelpView()
        lay.addWidget(self.view)
        key, _, heading = topic.partition("#")
        self.view.show_section(key, heading or None)


class HelpView(DocView):
    """Benutzerhandbuch als eigener Tab: Abschnittsliste mit Suche, rechts
    der gewaehlte Abschnitt (geteilte DocView). Rein statisch (kein
    Repo-Zugriff), daher kein refresh()."""

    def __init__(self) -> None:
        super().__init__([(title, title, md) for title, md in _MANUAL_SECTIONS],
                         placeholder="Handbuch durchsuchen …")
