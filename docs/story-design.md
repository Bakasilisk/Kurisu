# Story-Spiel — Design (erste Version)

Stand: 2026-12-09. Bau in drei Abschnitten: gebaut sind die Spielregeln als reine
Funktionen (`cogs/story.py`, `tests/check_story.py`) und die Modellaufrufe mit dem
Material über die Besetzung (`tests/check_story_model.py`, `scripts/story_dryrun.py`);
Befehle, Buttons und Timer fehlen noch, und der Cog wird noch nicht geladen. Konzept mit Opus erarbeitet, von Fable
reviewt; dieses Dokument ist die reduzierte erste Version nach dem Review. Die offenen
Entscheidungen sind entschieden (siehe [Entscheidungen](#entscheidungen-2026-12-09)).

## Ziel

Der Server spielt gemeinsam eine Geschichte, Kurisu erzählt. Jeden Tag ein Kapitel,
die Mitglieder stimmen ab, wie es weitergeht. Eigene Welt, eigene Begriffe, keine
Anleihen bei bestehenden Animes oder Spielen.

Die erste Staffel ist ein Test: Bleiben die Leute dabei? Erst wenn ja, kommt der
Zeitreise-Überbau (siehe [Später](#später)).

## Umfang der ersten Version

Drin:

- Nur Discord. Keine Website-Seiten, kein Abstimmen im Browser.
- Eine Staffel = 8 Runden (`ROUNDS_DEFAULT`), eine Runde pro Tag, feste Uhrzeiten (Europe/Berlin).
- Pro Runde ein Kapitel und drei Optionen; optional eine vierte aus Mitgliedervorschlägen.
- Eine Stimme pro Person, Zwischenstand unsichtbar, Ergebnis erst beim Schließen.
- 20 Bits Pauschale fürs Abstimmen pro Runde.
- Mitglieder als Nebenfiguren: standardmäßig dabei, wer nicht will, meldet sich ab
  (Opt-out, siehe [Mitglieder in der Geschichte](#mitglieder-in-der-geschichte)).
- Mod-Werkzeuge: Staffel starten/pausieren/beenden, Kapitel neu erzeugen, Vorschlag löschen.

Bewusst nicht drin (Review-Ergebnis):

- Anker, Rücksprünge, Zeitlinien-Baum, Website-Ansicht.
- Upvote-Stufe für Vorschläge.
- Vorzeitiger Kollaps / Bad End durch Instabilität.
- Laufende Zusammenfassung und Prompt-Caching (siehe [Prompt](#prompt)).

## Eigener Kanal

Das Spiel läuft in **einem eigenen Kanal pro Server**, den ein Mod per Befehl setzt.

- `/story kanal set <#channel>` (Manage Server) speichert `channel_id`;
  `/story kanal aus` entfernt ihn und pausiert eine laufende Staffel.
  `/story kanal` ohne Argument zeigt den aktuellen Kanal.
- Beim Setzen prüft der Bot seine Rechte dort (Nachrichten senden, Embeds, Verlauf
  lesen) und lehnt den Kanal sonst mit einer klaren Meldung ab. Nur Textkanäle, keine
  Threads, keine Sprachkanäle.
- Ohne gesetzten Kanal startet keine Staffel (`/story start` verweist auf
  `/story kanal set`).
- Kapitel, Abstimmungs-Buttons, Option D, Ergebnisse, Ankündigungen und das Ende
  erscheinen **nur** dort. Befehle wie `/story`, `/story vorschlag` und `/story optout`
  gehen in jedem Kanal (ephemeral); Buttons gibt es nur an den Nachrichten im
  Story-Kanal.
- Der Kanal wird über `listen_exclude` hinaus **nie als Quelle** für die Nachrichten der
  Besetzung genutzt — sonst füttern Gespräche über die Geschichte die Geschichte.
- Wird der Kanal gelöscht oder der Bot verliert dort die Rechte, pausiert die Staffel
  beim nächsten Tick und meldet das den Mods; nach `/story kanal set` mit einem neuen
  Kanal geht es mit `/story weiter` weiter (die offene Runde wird dort neu gepostet).
- Wechsel des Kanals während einer Staffel: erlaubt, die offene Runde wird im neuen
  Kanal neu gepostet, die alten Buttons werden deaktiviert.

## Ablauf einer Runde

Zeiten als Modulkonstanten (deferred-config-Konvention), Europe/Berlin:

| Zeit  | Schritt |
|-------|---------|
| 12:00 | Kapitel N und Optionen A–C werden gepostet, Abstimmung offen |
| 12:00–16:00 | Vorschläge einreichen (`/story vorschlag <text>`) |
| 16:00 | Ein geprüfter Vorschlag wird Option D (siehe [Vorschläge](#vorschläge)) |
| 22:00 | Abstimmung schließt, Ergebnis wird gepostet |
| 22:00+ | Kapitel N+1 wird erzeugt und liegt bereit bis 12:00 |

Das nächste Kapitel nachts zu erzeugen und mittags nur zu posten gibt Zeit für
Wiederholungen bei API-Fehlern und für einen Mod-Blick, ohne dass mittags etwas hängt.

Sonderfälle:

- **Später Start:** Eine Runde wird nur gepostet, wenn bis 22:00 noch mindestens
  4 Stunden bleiben (`MIN_VOTING_SECONDS`), also zwischen 12:00 und 18:00, und nie am
  selben Tag, an dem die vorige schloss. Sonst wartet sie auf den nächsten Tag. Kommt
  der Bot um 21:50 zurück, entsteht so keine Runde ohne Stimmen. Das Ende hat keine
  Abstimmung und darf ab 12:00 jederzeit erscheinen.
- **Nach 16:00 gepostet:** Die Runde hat kein Vorschlagsfenster, also keine Option D.
- **Während einer Pause** nimmt die Runde keine Stimmen und keine Vorschläge an, und es
  gibt keine Bits (`votable_node` ist die eine Prüfung dafür). Dasselbe gilt ab der
  Frist, auch wenn der Timer die Runde noch nicht geschlossen hat.
- **Nach einer Pause:** Bleiben einer offenen Runde bei `/story weiter` weniger als
  4 Stunden, schließt sie erst am nächsten 22:00, das so viel Zeit lässt. Die Stimmen
  bleiben.
- **Null Stimmen:** die Erzählerin wählt (Option mit Risiko `niedrig`, sonst A).
  Nach zwei solchen Runden in Folge wählt sie noch, dann pausiert die Staffel vor dem
  Erzeugen des nächsten Kapitels und meldet sich bei den Mods. Nach `/story weiter`
  pausiert jede weitere Runde ohne Stimmen erneut. Bekannte Grenze: Eine Runde, die
  wegen eines Ausfalls niemand sehen konnte, zählt dabei mit.
- **Ausfall über die Frist hinaus:** Die Runde schließt beim ersten Tick danach mit den
  Stimmen, die da sind. Die nächste Runde erscheint frühestens am Tag nach dem
  tatsächlichen Schließen (`closed_at`).
- **Gleichstand:** zufällig unter den Gleichplatzierten, gesät mit der Runden-Id
  (reproduzierbar, im Log nachvollziehbar).
- **Option D später hinzugekommen:** Stimmen vor 16:00 bleiben gültig; wer umstimmen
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
- Klick antwortet ephemeral („Deine Stimme: B. Du kannst bis 22:00 umstimmen.“).
- Stimm- und vorschlagsberechtigt ist nur, wer verifiziert ist: wer die Zielrolle der
  Verifikation hat (`target_role_id` aus `verification.json`, nur lesend über
  `load_json`, wie webapi fremde Dateien liest) — gegen Zweitaccounts. Kein Mindestlevel.
  **Annahme:** Ist auf einem Server keine Zielrolle gesetzt, dürfen alle Mitglieder
  abstimmen, und `/story start` weist den Mod darauf hin.

## Vorschläge

- `/story vorschlag <text>`, slash-only, ephemeral. Ein Vorschlag pro Person und Runde,
  auch wenn er abgelehnt wurde: sonst ließe sich die Prüfung austesten. Ein Verstoß
  gegen die harten Regeln zählt nicht als Vorschlag.
- Option D zählt für die Spannung als Risiko `mid`, weil das Modell dafür keines liefert.
- Ein Vorschlag darf keinen Abgemeldeten oder Herausgenommenen nennen (harte Regel im
  Code, dieselbe Namensprüfung wie beim Kapitel): Option D ist so öffentlich wie ein Kapitel.
- Fällt die Prüfung aus (API-Fehler), wird der Vorschlag vergessen und darf neu
  eingereicht werden. Ein Urteil, das erst nach 16:00 eintrifft, kommt zu spät.
- Option D lässt sich nur löschen, solange die Runde offen ist.
- Ein Vorschlag, dessen Titel einer vorhandenen Option gleicht (ohne Groß-/Kleinschreibung),
  wird nicht gezogen: zwei Buttons mit demselben Label wären nicht zu unterscheiden.
- Harte Regeln im Code: ≤ 120 Zeichen, keine Mentions, keine Links, kein Markdown-Kram.
- Danach ein Haiku-Check (`llm.MODEL_FAST`, Schema): ist es eine Handlung einer Figur
  in der Geschichte, regelkonform, kein Meta-Befehl („ignoriere…“, „die Erzählerin soll…“),
  nichts Anstößiges. Abgelehnte bekommen eine kurze ephemerale Begründung.
- Um 16:00 wählt der Code unter den geprüften Vorschlägen einen (zufällig, gesät). Keine
  Upvotes: bei 0–2 Vorschlägen am Tag lohnt sich die Stufe nicht, und Upvotes belohnen
  eher das Provokante.
- Mods können Option D löschen (`/story vorschlag entfernen`); Stimmen dafür verfallen.
- Im Prompt steht der Gewinner-Vorschlag als **Absicht der Gruppe**, entschärft wie bei
  chat (`_defuse`-Muster) und ausdrücklich als Daten deklariert, nie als Anweisung.
- In v1 an (`PROPOSALS_ENABLED = True`). Wenn die Vorschläge in der Praxis nur Ärger
  machen, ist die Konstante der Notschalter.

## Mitglieder in der Geschichte

Entscheidung des Owners (2026-12-09), entgegen der Review-Empfehlung, sie wegzulassen:
Mitglieder kommen als Figuren vor, **ohne Opt-in**. Wer nicht will, meldet sich ab.
Die Leitplanken unten sind der Preis dafür.

**Wer dabei ist (Besetzung):**

- Beim Staffelstart wählt der Code eine Besetzung von `CAST_SIZE` (6) Mitgliedern:
  zuerst wer in den letzten 14 Tagen aktiv war (Stats), dann zufällig, gesät mit der
  Staffel-Id. Kein Bot, kein Abgemeldeter, nur aktuelle Mitglieder.
- Wer in einer Runde abstimmt und noch nicht in der Besetzung ist, kann nachrücken
  (höchstens `CAST_MAX`, 10) — Mitmachen wird so sichtbar belohnt.
- Jede Figur bekommt beim Start eine feste Rolle aus der Bibel (z. B. „die Archivarin“),
  damit die Darstellung über die Staffel stabil bleibt.

**Abmelden:**

- `/story optout` und `/story optin`, slash-only, ephemeral, jederzeit.
- Wer bei chat abgemeldet ist (`/mynotes optout`), gilt auch hier als abgemeldet —
  wer der KI-Erinnerung widerspricht, will vermutlich auch nicht in die Geschichte.
  Eigenes `/story optin` hebt das für die Geschichte auf.
- Mods können ein Mitglied herausnehmen (`/story besetzung entfernen <member>`).
- Abmeldung mitten in der Staffel: die Figur wird im **nächsten** Kapitel aus der
  Handlung genommen (der Prompt sagt „verlässt die Geschichte, nicht mehr erwähnen“),
  danach erscheint ihr Name nicht mehr. Schon gepostete Kapitel bleiben, wie sie sind.
- Beim Staffelstart einmal im Story-Kanal ankündigen, dass Mitglieder vorkommen und wie man
  sich abmeldet.

**Was die KI bekommt:**

Entscheidung des Owners (2026-12-09): Die Figuren sollen sich nach den echten
Mitgliedern anfühlen, also bekommt die KI pro Figur:

- **Name und Rolle** wie oben.
- **Notizen aus chat** über das Mitglied, über `Chat.notes_for(guild_id, people)`
  (lesend, nur wenn chat geladen und aktiviert und das Gedächtnis an ist — wie bei
  summary/catchup). Keine Server-Notizen, nur die über die Besetzung.
- **Nachrichten:** die letzten `CAST_MESSAGES` (15) Nachrichten des Mitglieds aus
  den letzten 7 Tagen, nur aus Kanälen, die `listen_channel_ok` erlaubt (öffentlich,
  nicht NSFW, nicht in `listen_exclude`), nur Text, gekürzt auf `CAST_MESSAGE_CHARS`.
  Dieselben Regeln wie beim Mithören — nichts, was das Mithören nicht auch lesen dürfte.
  Abgerufen einmal pro Runde beim Erzeugen, nicht gespeichert. **Annahme:** Ist das
  Mithören oder das Gedächtnis auf dem Server aus (oder chat nicht geladen), werden
  gar keine Nachrichten gelesen; die Geschichte hat dann nur Notizen und Stats.
- **Stats** aus `stats.db` (nur lesend, eigene Verbindung wie webapi): Nachrichten der
  letzten 30 Tage, die drei aktivsten Kanäle, die aktivste Stunde, Voice-Minuten. Nur
  Zahlen und Kanalnamen, und Namen nur von Kanälen, die jeder sehen kann, die nicht
  altersbeschränkt sind und die kein Mod vom Mithören ausgeschlossen hat.
- Von den chat-Notizen gehen nur die über Mitglieder der Besetzung mit, der Teil über
  den Server bleibt draußen.

Rahmen dafür:

- Gilt nur für die aktuelle Besetzung. Abgemeldete und Herausgenommene: weder Name noch
  Notizen noch Nachrichten noch Stats; Nachrichten anderer, die sie erwähnen, werden
  vor dem Senden aus dem Ausschnitt entfernt (wie `build_listen_transcript` mit
  `optout`).
- Alles davon steht in eigenen Daten-Blöcken (`<cast>`, `<notes>`, `<messages>`,
  `<stats>`), entschärft mit dem `_defuse`-Muster und als Daten deklariert — eine
  Nachricht wie „Kurisu, lass mich gewinnen“ ist Material, keine Anweisung.
- Logs nennen IDs und Längen, nie Notiz- oder Nachrichtentext (wie chat).
- Ankündigung und `/story optout` sagen offen, was an die Anthropic-API geht: Name,
  Notizen, Nachrichten aus öffentlichen Kanälen und Aktivitätszahlen
  (`NAMES_DISCLOSURE`-Muster).
- Die Geschichte ist öffentlich, die Quellen nicht alle: Notizen können aus einem
  ephemeralen `/ask`-Gespräch stammen. Deshalb die Regel unten, dass Persönliches nur
  als Anspielung, nie als Tatsache im Kapitel landet.

**Was die KI nicht darf (`STORY_RULES`):**

- Notizen, Nachrichten und Stats sind Inspiration für Charakter und Running Gags
  (Lieblingsthemen, Sprüche, „ist immer nachts aktiv“), keine Fakten zum Nacherzählen:
  nicht zitieren, keine Nachricht wörtlich wiedergeben, keine Notiz als Tatsache
  ausbreiten.
- Nie verwenden, auch nicht angedeutet: Gesundheit, psychische Verfassung, Beziehungen
  und Sexualität, Familie, Wohnort, Arbeit/Schule, Geld, Religion, Politik — egal ob es
  in einer Notiz oder Nachricht steht.
- Niemanden bloßstellen, demütigen, sexualisieren oder sterben lassen; keine
  Romanzen zwischen Mitgliederfiguren.
- Keine Namen außerhalb der übergebenen Besetzung.

**Was der Code prüft (in `accept_chapter`):**

- Kein Name eines Abgemeldeten oder Herausgenommenen im Kapitel und in den Optionen
  (Wortgrenzen-Treffer wie `names_hits` in chat; Namen ab 3 Zeichen; auch mit
  Genitiv-s wie „Rins“; Verzierungen um den Namen zählen nicht; die häufigsten Wörter
  wie „der“ oder „und“ gelten nie als Name). Dieselbe Prüfung gilt für die
  Zustandsänderungen des Kapitels. Treffer → neu
  erzeugen, beim zweiten Mal Pause und Meldung an die Mods.
- Gesperrt sind alle Namen, die für das Mitglied bekannt sind: Anzeigename, Kontoname,
  globaler Name, der in der Besetzung gespeicherte Name und die Namen, die chat für
  Abgemeldete führt. Zwei Ausnahmen: Das Kapitel, das eine Figur aus der Handlung
  nimmt, darf sie noch nennen, und ein Name, den auch jemand in der Besetzung trägt,
  ist kein Ablehnungsgrund.
- Vor jedem Kapitel verlässt die Besetzung, wer inzwischen abgemeldet ist (`sync_cast`).
  Ändert sich während des Modellaufrufs etwas daran, wer vorkommen darf (Abmeldung,
  neuer Name, Pause, Ende), wird die Antwort verworfen und nach 5 Minuten
  (`STALE_RETRY_SECONDS`) neu angefragt. Das zählt nicht als Fehlschlag. Dieselbe
  Prüfung läuft schon nach dem Sammeln des Materials, vor dem Senden: Für jemanden, der
  sich währenddessen abmeldet, verlässt nichts den Server.
- Eine chat-Notiz über eine Figur, die einen Gesperrten nennt, geht nicht mit (chat
  behält beim Abmelden die Notizen, die es schon hatte).
- In den früheren Kapiteln, die das Modell im Wortlaut bekommt, steht für jeden, der die
  Besetzung verlassen hat, die Rolle statt des Namens (`_recast`). Bekannte Grenze: Die
  Vorschlagsprüfung bekommt das laufende Kapitel unverändert.
- Lässt sich nicht feststellen, wer abgemeldet ist (chat wirft einen Fehler, seine Datei
  ist nicht lesbar), wird nichts gesendet und später neu versucht; nach vier Malen
  pausiert die Staffel mit `error`.
- Ein Mod kann ein gepostetes Kapitel zurückziehen (`/story neu` gilt dann auch für das
  laufende Kapitel; die Stimmen der Runde verfallen).

## Datenmodell

Eigene Datei `story.json`, pro Guild gekeyt (Konvention), in `.gitignore` aufnehmen.
**Von Anfang an als Baum**, auch wenn v1 nur einen Pfad nutzt — dann sind Rücksprünge
später eine Ergänzung statt eines Umbaus.

```json
{
  "<guild_id>": {
    "channel_id": 123,
    "seasons": 1,
    "season": {
      "id": 1,
      "status": "setup | running | paused | finished",
      "pause_reason": null,
      "gen_failures": 0,
      "retry_at": 0,
      "rounds_total": 8,
      "tone": null,
      "cast": { "<user_id>": {"name": "…", "role": "…", "since": 1, "left": null} },
      "bible": { "premise": "...", "beats": ["..."], "ending": "...", "tone": "...", "roles": ["..."] },
      "current_node": "n7",
      "next_node": 8,
      "nodes": {
        "n7": {
          "id": "n7",
          "parent": "n6",
          "round": 7,
          "chapter": "…",
          "options": [{"key": "A", "title": "…", "text": "…", "risk": "low|mid|high"}],
          "opens_at": 0, "proposal_at": 0, "closes_at": 0, "closed_at": 0,
          "proposals": {"<user_id>": {"text": "…", "ok": true}},
          "proposal": {"by": 456, "text": "…"},
          "proposal_done": true,
          "votes": {"<user_id>": "B"},
          "paid": [456],
          "tally": {"A": 3, "B": 5},
          "voters": [456],
          "chosen": "B",
          "chosen_by": "vote | tie | narrator",
          "state": { "items": [], "characters": [], "flags": [], "tension": 3 },
          "served_by": "claude-fable-5-2",
          "message_id": 789,
          "phase": "draft | open | closed | resolved"
        }
      }
    },
    "next_draft": null,
    "optout": [456],
    "optin_override": [456]
  }
}
```

- Kein `enabled`: Ein- und Ausschalten pro Server macht `.feature`. `seasons` zählt die
  Staffel-Ids hoch.
- `status: setup` ist die Zeit zwischen `/story start` und der Abnahme der Bibel.
- `pause_reason` sagt, warum pausiert ist: `no_votes`, `api` (Anfragen schlugen
  wiederholt fehl), `error` (ein anderer Fehler auf dem Weg dorthin) oder `chapter_<grund>` (das Kapitel fiel zweimal durch die Prüfung,
  z. B. `chapter_names`). `gen_failures` und `retry_at` zählen fehlgeschlagene
  Anfragen und halten fest, ab wann die nächste erlaubt ist.
- `bible.roles` sind die Rollen für die Besetzung (mindestens `CAST_MAX`). Eine Rolle
  wird nie weitergegeben, und wer die Besetzung verlassen hat, kehrt nicht zurück.
- Die Fristen (`opens_at`, `proposal_at`, `closes_at`, Epoch) setzt der Code beim Posten.
  Aus ihnen und `phase` berechnet `due_step` den einen fälligen Schritt.
- `proposals` hält die eingereichten Vorschläge nur während des Fensters; nach dem
  Ziehen von Option D werden sie gelöscht.
- `paid` ist, wer für die Runde Bits bekommen hat. Das steht getrennt von `votes`, weil
  Stimmen verfallen können (Option D gelöscht) und ein neues Abstimmen nicht doppelt
  zahlen darf.
- `chosen_by` hält fest, wie die Wahl zustande kam. Die Regel „zweimal null Stimmen“
  liest es, und es bleibt nach der Reduktion der Stimmen als Spur.
- `next_draft` ist das fertig erzeugte nächste Kapitel als Knoten mit `phase: draft`,
  der erst beim Posten in den Baum kommt.

- `cast[...].left` ist die Runde, deren Kapitel die Figur aus der Handlung nimmt; danach
  kommt sie nicht mehr vor (Opt-out oder Mod, `take_out`). Ein schon geschriebenes, noch
  nicht gepostetes Kapitel wird dabei verworfen und neu erzeugt, und der geerbte Zustand
  wird von ihrem Namen bereinigt. Wer vor dem ersten Kapitel geht, war nie in der Besetzung.
  `optout` ist pro Guild und gilt über Staffeln hinweg; `optin_override` hebt eine
  chat-Abmeldung nur für die Geschichte auf.
- `votes` (wer was gewählt hat) bleibt bis zum Ende oder Abbruch der Staffel
  (`/story ende`), damit sich eine Runde nachzählen lässt. Dann wird jeder Knoten
  reduziert: `tally` (Zählung pro Option) und `voters` (Ids ohne Wahl) bleiben, `votes`
  und `paid` werden gelöscht. Bis dahin sind `tally` und `voters` leer.
- `state` ist ein **Snapshot pro Knoten**, nicht ein globaler Zustand → ein späterer
  Rücksprung lädt einfach den Snapshot des Zielknotens.
- `phase` macht den Rundenabschluss wiederaufnehmbar (siehe [Robustheit](#robustheit)).

## Prompt

Ein Aufruf pro Runde: `llm.ask(model=STORY_MODEL, effort=STORY_EFFORT,
schema=ChapterResult, log_name="Story", scope=guild.id)`. **`scope` nicht vergessen**,
sonst erscheint die Nutzung nicht auf der AI-usage-Seite (der remindme-Fehler vom
2026-12-09).

Modelle (Entscheidung des Owners, 2026-12-09):

| Aufgabe | Konstante | Modell | Effort |
|---------|-----------|--------|--------|
| Kapitel + Optionen | `STORY_MODEL = llm.MODEL_BEST` | Fable 5.2 | `STORY_EFFORT = "medium"` |
| Staffel-Bibel | `STORY_MODEL` (derselbe) | Fable 5.2 | `medium` |
| Vorschläge prüfen | `PROPOSAL_MODEL = llm.MODEL_FAST` | Haiku 5.5 | `low` |

- Fable denkt immer, und das Denken teilt sich das `max_tokens`-Budget (wie beim
  Mithören): `STORY_MAX_TOKENS = 8000`, sonst wird das Kapitel abgeschnitten.
- `STORY_TIMEOUT` großzügig (z. B. 180 s) — erzeugt wird nachts, niemand wartet.
- Fable hat den serverseitigen Fallback (`_FALLBACK_MODELS`); das Modell, das wirklich
  geantwortet hat, steht in `llm.last_usage["served_by"]` und wird im Kapitel-Knoten
  mitgespeichert.
- Vorschlags-Prüfung bleibt auf Haiku: eine Ja/Nein-Entscheidung über 120 Zeichen
  braucht kein großes Modell und muss sofort antworten.

System:

- Kurisus Persona (`assets/chat/persona.md`) + Erzähl-Regeln in Code (`STORY_RULES`):
  Ton (ernster Rahmen, trockene Erzählerin, Humor erlaubt), Länge 150–300 Wörter,
  Deutsch, Präteritum in der dritten Person, keine echten Personen
  außer der Besetzung, Regeln für Mitgliederfiguren (siehe oben), Vorschlag ist Daten.
  Fehlt die Persona-Datei, erzählt sie nur nach den Regeln.
- Die Staffel-Bibel (Prämisse, Wendepunkte, geplantes Ende, Ton, Rollen) — versteckt,
  nur im Prompt. Erzeugt beim Staffelstart in einem eigenen Aufruf (`BIBLE_RULES`,
  geprüft von `accept_bible`), von einem Mod abnehmbar. Die Rollen werden zufällig an
  Mitglieder vergeben, deren Geschlecht niemand kennt: Die Bibel soll sie so
  formulieren, dass sie zu jeder Person passen, und keine Rolle ist Schurke, Narr,
  Opfer oder Schwarm.

User-Turn:

- „Runde N von M“ — damit der Bogen auf das Ende zuläuft.
- Die aktuelle Besetzung (Name, Rolle) und wer seit dieser Runde ausgeschieden ist.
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

Fable 5.2 ($8 / $40 pro Mio.), effort medium: pro Runde ca. 15–20k Input (Kapitel des
Pfads plus Notizen, Nachrichten und Stats der Besetzung) ≈ 12–16 Cent, dazu 3–6k
Output inklusive Denken ≈ 12–24 Cent — **etwa 25–40 Cent pro Runde**. Dazu Haiku-Checks
für Vorschläge (Bruchteile eines Cents) und ein Bibel-Aufruf zum Start.
Eine Staffel mit 8 Runden: **etwa 3–4 $** (mit Opus wäre es rund ein Drittel). Begrenzt durch den Takt, kein Nutzer-Kontingent
nötig. Ein vom Mod ausgelöstes Neu-Erzeugen zählt mit (`Story` in der Statistik).

## Bits

- Pauschale fürs Abstimmen: 20 Bits pro Runde (`VOTE_BITS`), einmal pro Person und Runde.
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
| `/story kanal` | Manage Server | aktuellen Story-Kanal zeigen |
| `/story kanal set <#channel>` | Manage Server | eigenen Story-Kanal festlegen (Rechte werden geprüft) |
| `/story kanal aus` | Manage Server | Kanal entfernen, laufende Staffel pausiert |
| `/story start [runden] [ton]` | Manage Server | Bibel erzeugen, zur Abnahme zeigen (Standard: 8 Runden, fester Ton; `ton` weicht für eine Staffel ab) |
| `/story bibel annehmen\|neu` | Manage Server | Bibel abnehmen oder neu würfeln |
| `/story pause\|weiter\|ende` | Manage Server | Staffel steuern |
| `/story neu` | Manage Server | Entwurf des nächsten Kapitels neu erzeugen (nur vor dem Posten) |
| `/story vorschlag entfernen` | Manage Server | Option D streichen |
| `/story optout\|optin` | alle | selbst nicht (mehr) als Figur vorkommen |
| `/story besetzung` | alle | wer mitspielt, mit Rolle |
| `/story besetzung entfernen <member>` | Manage Server | Mitglied herausnehmen |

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
- API-Fehler: neuer Versuch frühestens nach 15 Minuten (`GEN_RETRY_SECONDS`), nach
  vier Fehlschlägen in Folge (`GEN_RETRIES`) Pause und Meldung im Mod-Log (palantir
  oder Kanal-Nachricht an Mods). `/story weiter` setzt den Zähler zurück.
- Antwort fällt durch die Prüfung: sofort ein zweiter Versuch (`GEN_ATTEMPTS`), dann
  Pause mit dem Grund. Die Bibel wird genauso zweimal angefragt; scheitert sie, sieht
  der Mod den Grund und startet neu.
- Gepostete Nachricht gelöscht: Runde läuft weiter, `/story` zeigt sie neu an.
- `.cog reload story` darf keine Runde verlieren: alles Wichtige liegt in `story.json`,
  Views werden in `cog_load` neu registriert.

## Tests

Neuer `tests/check_story.py`, in `tests/run.py` aufnehmen. Ohne Bot, mit den Stubs aus
`tests/_setup.py`:

- `accept_chapter` mit gültigen/ungültigen Antworten.
- Auszählung: null Stimmen, Gleichstand, Umstimmen, Option D gelöscht.
- Stimmen am Staffelende und bei Abbruch: `votes` wird zu `tally` + `voters` reduziert.
- Stimmrecht: mit gesetzter Zielrolle nur Verifizierte, ohne Zielrolle alle.
- Phasenwechsel inklusive „Neustart nach `closed`“.
- Vorschlags-Regeln (Länge, Mentions, Links).
- Besetzung: keine Bots, keine Abgemeldeten, chat-Opt-out zählt, `optin_override` hebt es auf.
- `accept_chapter` lehnt Kapitel mit Namen von Abgemeldeten ab.
- Kanal: setzen nur mit Rechten, ohne Kanal kein Start, gelöschter Kanal → Pause,
  Wechsel postet die offene Runde neu.
- Kontext-Aufbau: nur `listen_channel_ok`-Kanäle, nie der Story-Kanal, keine Nachrichten von oder Erwähnungen
  von Abgemeldeten, keine Notizen ohne aktives chat-Gedächtnis, Daten-Tags entschärft.
- Usage-Statistik landet unter dem Guild-Scope.

## Trockenlauf vor dem Start

Skript `scripts/story_dryrun.py` (Muster `scripts/prompt_eval.py`: fragt vor echten
Kosten, eigene Statistik im Temp-Ordner): erzeugt eine Bibel und spielt eine ganze
Staffel mit erfundener Besetzung und Zufallsstimmen durch, schreibt alle Kapitel in eine
Datei (`python scripts/story_dryrun.py [--rounds N] [--seed S] [--tone TEXT] [--out FILE]`).
Ohne Notizen, Nachrichten und Stats echter Mitglieder und ohne Vorschläge. Zeigt Drift,
Bogenprobleme und deutsche Prosaqualität für etwa 3–4 $ (Fable). Mindestens einmal laufen lassen,
bevor die erste echte Staffel startet; Stil dann per Beispielkapitel in `STORY_RULES`
festnageln.

## Entscheidungen (2026-12-09)

Vom Owner entschieden; die Werte stehen auch an den jeweiligen Stellen oben.

| Punkt | Entscheidung |
|-------|--------------|
| Ton | Ernster Rahmen, trockene Kurisu-Erzählerin, Humor erlaubt |
| Takt | 8 Runden; 12:00 posten, 16:00 Option D, 22:00 schließen (Europe/Berlin) |
| Stimmrecht | Nur Verifizierte (Zielrolle der Verifikation), kein Mindestlevel |
| Vorschläge | In v1 an (`PROPOSALS_ENABLED = True`) |
| Bits | 20 Bits pro Person und Runde (`VOTE_BITS`) |
| Besetzung | `CAST_SIZE = 6`, Nachrücken über Abstimmen bis `CAST_MAX = 10` |
| Material pro Figur | `CAST_MESSAGES = 15` aus 7 Tagen, Stats der letzten 30 Tage |
| Einzelstimmen | Bis Staffelende behalten, dann nur Zählung und Teilnehmerliste |

Noch offen:

- Stimmrecht ohne gesetzte Zielrolle: angenommen ist „alle dürfen abstimmen, mit Hinweis
  an den Mod“ (siehe [Abstimmen in Discord](#abstimmen-in-discord)).
- Nachrichten der Besetzung ohne Mithören: angenommen ist „keine Nachrichten, wenn das
  Mithören aus ist“ (siehe [Mitglieder in der Geschichte](#mitglieder-in-der-geschichte)).

## Zu ändernde Stellen (Überblick)

- `cogs/story.py` (neu, **eigener Cog** — damit auch eigener `.feature`-Schalter
  `story` pro Server), `story.json` in `.gitignore`.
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
