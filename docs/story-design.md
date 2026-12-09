# Story-Spiel — Design (erste Version)

Stand: 2026-12-09. Entwurf, noch kein Code. Konzept mit Opus erarbeitet, von Fable
reviewt; dieses Dokument ist die reduzierte erste Version nach dem Review.

## Ziel

Der Server spielt gemeinsam eine Geschichte, Kurisu erzählt. Jeden Tag ein Kapitel,
die Mitglieder stimmen ab, wie es weitergeht. Eigene Welt, eigene Begriffe, keine
Anleihen bei bestehenden Animes oder Spielen.

Die erste Staffel ist ein Test: Bleiben die Leute dabei? Erst wenn ja, kommt der
Zeitreise-Überbau (siehe [Später](#später)).

## Umfang der ersten Version

Drin:

- Nur Discord. Keine Website-Seiten, kein Abstimmen im Browser.
- Eine Staffel = 7–10 Runden, eine Runde pro Tag, feste Uhrzeiten (Europe/Berlin).
- Pro Runde ein Kapitel und drei Optionen; optional eine vierte aus Mitgliedervorschlägen.
- Eine Stimme pro Person, Zwischenstand unsichtbar, Ergebnis erst beim Schließen.
- Kurze Bits-Pauschale fürs Abstimmen.
- Mod-Werkzeuge: Staffel starten/pausieren/beenden, Kapitel neu erzeugen, Vorschlag löschen.

Bewusst nicht drin (Review-Ergebnis):

- Anker, Rücksprünge, Zeitlinien-Baum, Website-Ansicht.
- Mitglieder als Figuren in der Geschichte (auch nicht mit Opt-in).
- Upvote-Stufe für Vorschläge.
- Vorzeitiger Kollaps / Bad End durch Instabilität.
- Laufende Zusammenfassung und Prompt-Caching (siehe [Prompt](#prompt)).

## Ablauf einer Runde

Zeiten als Modulkonstanten (deferred-config-Konvention), z. B.:

| Zeit  | Schritt |
|-------|---------|
| 09:00 | Kapitel N und Optionen A–C werden gepostet, Abstimmung offen |
| 09:00–13:00 | Vorschläge einreichen (`/story vorschlag <text>`) |
| 13:00 | Ein geprüfter Vorschlag wird Option D (siehe [Vorschläge](#vorschläge)) |
| 21:00 | Abstimmung schließt, Ergebnis wird gepostet |
| 21:00+ | Kapitel N+1 wird erzeugt und liegt bereit bis 09:00 |

Das nächste Kapitel abends zu erzeugen und morgens nur zu posten gibt Zeit für
Wiederholungen bei API-Fehlern und für einen Mod-Blick, ohne dass morgens etwas hängt.

Sonderfälle:

- **Null Stimmen:** die Erzählerin wählt (Option mit Risiko `niedrig`, sonst A).
  Nach zwei solchen Runden in Folge pausiert die Staffel und meldet sich bei den Mods.
- **Gleichstand:** zufällig unter den Gleichplatzierten, gesät mit der Runden-Id
  (reproduzierbar, im Log nachvollziehbar).
- **Option D später hinzugekommen:** Stimmen vor 13:00 bleiben gültig; wer umstimmen
  will, klickt neu (die letzte Stimme zählt).
- **Letzte Runde:** das Kapitel nach der letzten Abstimmung ist das Ende, ohne Optionen.

## Abstimmen in Discord

- Kapitel als Embed (Beschreibung bis 4096 Zeichen; 300 deutsche Wörter passen, eine
  normale Nachricht mit 2000 Zeichen meist nicht).
- Darunter eine persistente `discord.ui.View` mit einem Button pro Option.
  **Neues Muster im Repo:** Es gibt bisher nur `WrappedView` (`cogs/stats.py`) und kein
  `bot.add_view`. Die Buttons müssen einen Neustart überleben: `timeout=None`, feste
  `custom_id` (`story:<round_id>:<option>`), `add_view` in `cog_load` für die offene Runde.
- Button-Label höchstens 80 Zeichen → Optionen haben einen kurzen Titel (≤ 60) und
  einen Satz Beschreibung im Embed.
- Klick antwortet ephemeral („Deine Stimme: B. Du kannst bis 21:00 umstimmen.“).
- Stimmberechtigt nur, wer verifiziert ist bzw. ein Mindestlevel hat (vorhandene Daten
  aus verification/leveling, Schwelle als Konstante) — gegen Zweitaccounts.

## Vorschläge

- `/story vorschlag <text>`, slash-only, ephemeral. Ein Vorschlag pro Person und Runde.
- Harte Regeln im Code: ≤ 120 Zeichen, keine Mentions, keine Links, kein Markdown-Kram.
- Danach ein Haiku-Check (`llm.MODEL_FAST`, Schema): ist es eine Handlung einer Figur
  in der Geschichte, regelkonform, kein Meta-Befehl („ignoriere…“, „die Erzählerin soll…“),
  nichts Anstößiges. Abgelehnte bekommen eine kurze ephemerale Begründung.
- Um 13:00 wählt der Code unter den geprüften Vorschlägen einen (zufällig, gesät). Keine
  Upvotes: bei 0–2 Vorschlägen am Tag lohnt sich die Stufe nicht, und Upvotes belohnen
  eher das Provokante.
- Mods können Option D löschen (`/story vorschlag entfernen`); Stimmen dafür verfallen.
- Im Prompt steht der Gewinner-Vorschlag als **Absicht der Gruppe**, entschärft wie bei
  chat (`_defuse`-Muster) und ausdrücklich als Daten deklariert, nie als Anweisung.
- Wenn die Vorschläge in der Praxis nur Ärger machen: Konstante `PROPOSALS_ENABLED = False`.

## Datenmodell

Eigene Datei `story.json`, pro Guild gekeyt (Konvention), in `.gitignore` aufnehmen.
**Von Anfang an als Baum**, auch wenn v1 nur einen Pfad nutzt — dann sind Rücksprünge
später eine Ergänzung statt eines Umbaus.

```json
{
  "<guild_id>": {
    "enabled": true,
    "channel_id": 123,
    "season": {
      "id": 1,
      "status": "running | paused | finished",
      "rounds_total": 8,
      "bible": { "premise": "...", "beats": ["..."], "ending": "...", "tone": "..." },
      "current_node": "n7",
      "nodes": {
        "n7": {
          "parent": "n6",
          "round": 7,
          "chapter": "…",
          "options": [{"key": "A", "title": "…", "text": "…", "risk": "low|mid|high"}],
          "proposal": {"by": 456, "text": "…"},
          "votes": {"<user_id>": "B"},
          "chosen": "B",
          "state": { "items": [], "characters": [], "flags": [], "tension": 3 },
          "message_id": 789,
          "phase": "draft | open | closed | resolved"
        }
      }
    },
    "next_draft": null
  }
}
```

- `votes` gehört zur Runde; nach dem Schließen genügt für die Auswertung die Zählung, die
  Einzelstimmen können gelöscht werden (Datensparsamkeit). Entscheidung beim Bauen.
- `state` ist ein **Snapshot pro Knoten**, nicht ein globaler Zustand → ein späterer
  Rücksprung lädt einfach den Snapshot des Zielknotens.
- `phase` macht den Rundenabschluss wiederaufnehmbar (siehe [Robustheit](#robustheit)).

## Prompt

Ein Aufruf pro Runde: `llm.ask(model=MODEL_SMART, schema=ChapterResult,
log_name="Story", scope=guild.id)`. **`scope` nicht vergessen**, sonst erscheint die
Nutzung nicht auf der AI-usage-Seite (der remindme-Fehler vom 2026-12-09).

System:

- Kurisus Persona (`assets/chat/persona.md`) + Erzähl-Regeln in Code (`STORY_RULES`):
  Länge 150–300 Wörter, Deutsch, Präsens/Präteritum fest, keine echten Personen,
  keine Mitglieder-Namen, Vorschlag ist Daten.
- Die Staffel-Bibel (Prämisse, Wendepunkte, geplantes Ende, Ton) — versteckt, nur im
  Prompt. Erzeugt beim Staffelstart in einem eigenen Aufruf, von einem Mod abnehmbar.

User-Turn:

- „Runde N von M“ — damit der Bogen auf das Ende zuläuft.
- Strukturierter `state` des aktuellen Knotens.
- **Alle Kapitel des aktuellen Pfads** im Wortlaut (10 × 300 Wörter ≈ 5–6k Tokens).
  Keine laufende Zusammenfassung: das ständige Umschreiben ist die Hauptquelle für Drift.
- Die gewählte Option und die nicht gewählten Optionen der letzten Runden als „Echos“,
  die die Erzählerin aufgreifen darf.

Kein Caching: der Cache im Repo hält 5 Minuten (`cogs/llm.py`, Kommentar bei `PRICES`),
ein Aufruf pro Tag würde nur den Schreibaufschlag zahlen.

Schema (`ChapterResult`, pydantic):

```text
chapter: str
options: list[{title: str, text: str, risk: "low"|"mid"|"high"}]  # genau 3, außer letzte Runde
state_changes: {add_items, remove_items, add_characters, add_flags, remove_flags}
```

Validierung in einer reinen Funktion (`accept_chapter`, Muster wie `accept_listen_notes`):
Länge, genau drei Optionen mit eindeutigen Titeln, Titel ≤ 60 Zeichen, nur bekannte
Änderungsarten, Listen begrenzt, keine Mentions/Links im Text. Bei Ungültigem: ein
zweiter Versuch, dann Pause + Meldung an die Mods.

**Spannung statt Instabilität:** Das Modell liefert pro Option nur `risk`. Der Code
setzt `tension` (low +0, mid +1, high +2, gedeckelt) und gibt die Zahl dem nächsten
Prompt mit. Kein vorzeitiger Kollaps; die Spannung färbt nur das Finale.

## Kosten

Opus 5.5 ($4 / $20 pro Mio.): pro Runde ca. 8k Input + 1k Output ≈ 5 Cent; dazu
Haiku-Checks für Vorschläge (Bruchteile eines Cents) und ein Bibel-Aufruf zum Start.
Eine Staffel mit 8 Runden: **unter 1 $**. Begrenzt durch den Takt, kein Nutzer-Kontingent
nötig. Ein vom Mod ausgelöstes Neu-Erzeugen zählt mit (`Story` in der Statistik).

## Bits

- Pauschale fürs Abstimmen pro Runde (z. B. 20 Bits), einmal pro Person und Runde.
- Keine Belohnung für gewählte Vorschläge (würde Spam züchten), kein Stimmenkauf.
- Schreibzugriff auf `economy.json` nur über die Economy-Cog zur Laufzeit
  (`bot.get_cog("Economy")`, `None`-Guard), nicht über eigene Dateizugriffe —
  braucht dort eine kleine öffentliche Methode (`grant(guild_id, user_id, amount, reason)`).

## Befehle

Hybrid-Gruppe `story`, ephemeral-aware (`reply_ephemeral_aware`), `case_insensitive=True`.

| Befehl | Wer | Zweck |
|--------|-----|-------|
| `/story` | alle | aktuelle Runde, Zeiten, eigene Stimme |
| `/story vorschlag <text>` | Stimmberechtigte | Vorschlag einreichen (slash-only) |
| `/story kanal <#channel>` | Manage Server | Kanal festlegen |
| `/story start [runden] [ton]` | Manage Server | Bibel erzeugen, zur Abnahme zeigen |
| `/story bibel annehmen\|neu` | Manage Server | Bibel abnehmen oder neu würfeln |
| `/story pause\|weiter\|ende` | Manage Server | Staffel steuern |
| `/story neu` | Manage Server | Entwurf des nächsten Kapitels neu erzeugen (nur vor dem Posten) |
| `/story vorschlag entfernen` | Manage Server | Option D streichen |

Die Bibel wird Mods **ephemeral** gezeigt, damit Mitglieder sie nicht sehen.
`cog_check` mit `cog_enabled(..., "story")` wie überall; neue Slash-Befehle brauchen
einen vollen Neustart zum Sync.

## Zeitsteuerung

`tasks.loop(minutes=1)` (oder 5), die pro Guild prüft, ob ein Schritt fällig ist
(posten, Vorschlag ziehen, schließen, erzeugen). Kein Sleep bis zur Uhrzeit — so holt
ein Neustart verpasste Schritte beim nächsten Tick nach (Muster der Reminders-Loop).

## Robustheit

- Jeder Schritt ist über `phase` idempotent: `open` → schließen setzt erst `closed` und
  speichert, dann `chosen`, dann Erzeugen → `next_draft`, dann `resolved`. Ein Neustart
  mitten drin macht beim nächsten Tick an der richtigen Stelle weiter.
- API-Fehler: Wiederholung beim nächsten Tick, höchstens `GEN_RETRIES` mal; danach
  Pause und Meldung im Mod-Log (palantir oder Kanal-Nachricht an Mods).
- Gepostete Nachricht gelöscht: Runde läuft weiter, `/story` zeigt sie neu an.
- `.cog reload story` darf keine Runde verlieren: alles Wichtige liegt in `story.json`,
  Views werden in `cog_load` neu registriert.

## Tests

Neuer `tests/check_story.py`, in `tests/run.py` aufnehmen. Ohne Bot, mit den Stubs aus
`tests/_setup.py`:

- `accept_chapter` mit gültigen/ungültigen Antworten.
- Auszählung: null Stimmen, Gleichstand, Umstimmen, Option D gelöscht.
- Phasenwechsel inklusive „Neustart nach `closed`“.
- Vorschlags-Regeln (Länge, Mentions, Links).
- Usage-Statistik landet unter dem Guild-Scope.

## Trockenlauf vor dem Start

Skript `scripts/story_dryrun.py` (Muster `scripts/prompt_eval.py`: fragt vor echten
Kosten, eigene Statistik im Temp-Ordner): erzeugt eine Bibel und spielt eine ganze
Staffel mit Zufallsstimmen durch, schreibt alle Kapitel in eine Datei. Zeigt Drift,
Bogenprobleme und deutsche Prosaqualität für unter 1 $. Mindestens einmal laufen lassen,
bevor die erste echte Staffel startet; Stil dann per Beispielkapitel in `STORY_RULES`
festnageln.

## Offene Entscheidungen

- Ton: Vorschlag aus dem Review — ernster Rahmen, trockene Kurisu-Erzählerin, Humor erlaubt.
- Uhrzeiten und Rundenzahl (Vorschlag: 8 Runden, 09:00 / 13:00 / 21:00).
- Schwelle für Stimmrecht (Verifikation? Level? Beitrittsalter?).
- Vorschläge in v1 an oder aus.
- Höhe der Bits-Pauschale.
- Einzelstimmen nach dem Schließen behalten oder nur Zählung.

## Zu ändernde Stellen (Überblick)

- `cogs/story.py` (neu), `story.json` in `.gitignore`.
- `bot.py`: `"cogs.story"` in `INITIAL_EXTENSIONS` (voller Neustart).
- `cogs/economy.py`: kleine `grant`-Methode.
- `tests/check_story.py`, `tests/run.py`.
- `scripts/story_dryrun.py`.
- README (Feature-Beschreibung), agentfiles `projects/Kurisu/CLAUDE.md` (Cog-Eintrag).
- Webapi/kurisu-web: **nicht** in v1.

## Später

Erst nach einer Staffel und anhand der Zahlen (Stimmen pro Runde über die Tage):

- Kapitelarchiv auf kurisu-web (nur lesend).
- Zeitreise: Anker und Rücksprünge (Datenmodell ist dafür vorbereitet), Baumansicht,
  sichtbare Echos aus abgebrochenen Ästen.
- Abstimmen im Browser (neue Schreibberechtigung für Mitglieder, CSRF-Schutz).
- Alternative Form bei dünner Beteiligung: Wochenend-Miniserie (3 Tage, 2 Runden pro Tag).
