# Kurisutina Discord Bot

An all-in-one, self-hosted Discord bot built on `discord.py`: moderation, automated raid/spam
defense, full server surveillance logging, leveling, and a bits economy. Zero infrastructure —
no external services; nearly everything persists to JSON files next to the code, with a single
local SQLite database (`stats.db`) for server statistics. Command prefix is `.`.

- [Features](#features):
  [Triggers](#triggers) ·
  [Moderation](#moderation) ·
  [Leveling](#leveling) ·
  [Economy](#economy) ·
  [Stats](#stats) ·
  [Verification](#verification) ·
  [Cerberus](#cerberus) ·
  [Palantir](#palantir) ·
  [Captions](#captions) ·
  [AI Detect](#ai-detect) ·
  [Trace Anime](#trace-anime) ·
  [AniList](#anilist) ·
  [Summary](#summary) ·
  [Catchup](#catchup) ·
  [Explain](#explain) ·
  [Chat](#chat) ·
  [Story](#story) ·
  [Reminders](#reminders) ·
  [Tickets](#tickets) ·
  [Export](#export) ·
  [Misc](#misc) ·
  [Web API](#web-api) ·
  [Help](#help) ·
  [Management](#management) ·
  [Logging & data files](#logging--data-files)
- [Setup Instructions](#setup-instructions)
- [Running as a Background Service (systemd)](#running-as-a-background-service-systemd)

## Features

Moderation, palantir, management, help, captions, aidetect, trace, anilist, summary, reminders,
tickets, export, stats, and story commands are also available as `/` slash commands with autocomplete
descriptions; slash invocations reply ephemerally (visible only to the invoker) while `.`
invocations reply publicly — except captions, aidetect, trace, and anilist, whose results always
reply publicly regardless of invocation method. Summary's two commands are also the ones where `/`
and `.` differ in *who* may run them, not just visibility: `/summary` and `/catchup` are open to
everyone, while `.summary` and `.catchup` require Manage Server (or the bot owner) — see
[Summary](#summary) and [Catchup](#catchup). Chat's `ask` is public either way, since its answers
are meant to be replied to; on `/ask`, a refusal made before she starts answering (limit reached, disabled, …) is
private, while a failure after that point is posted publicly. Story follows the same rule
(`/` private, `.` public), but some of its commands exist only as `/` commands, and its replies
are in German — see [Story](#story).
The economy sinks (`slots`) are prefix-only and public, matching the rest of the economy
cog. The other cogs are prefix-only.

Wherever a table lists a permission, the bot owner account can also run the command —
except verification and `feature`, which check the permission strictly. A bare
group command falls back to something sensible: help for `.cog`/`.feature`/`.ticket`,
status for `.modlog`/`.palantir`/`.ticket channel`, the server overview for `.stats`; under
`/` these are explicit subcommands (`/cog help`, `/modlog show`, …).

Command names, subcommand names, and keyword arguments chosen from a fixed set (`stats top`'s
`period`, cog/feature names, `cerberus mode`, palantir's categories) are case-insensitive —
`.stats User`, `.STATS top Week`, and `.Cog Reload Stats` all work the same as their lowercase
form. Names looked up against Discord itself (a member, role, or channel given by name rather
than mention or ID) still match however Discord stores them. The one deliberate exception among
the fixed-set arguments is `stats reset`'s `confirm`, which must be the exact lowercase word
`confirm` — a speed bump on an irreversible per-server data wipe.

### Triggers

Auto-replies on every message:

- "kurisutina" anywhere in a message (case-insensitive): _Hör auf mich_ **_Kurisutina_** _zu nennen!_
- "horny" (case-insensitive, whole word): "`@user` ist Horny!"
- "kurisu stimmt mir zu" (case-insensitive): "Wie kommst du darauf, dass ich dir zustimme?!"

None of them fires on a message that [Chat](#chat) answers itself (`.ask …`, or a reply to one
of her answers) — she reacts there in her own words.

| Command | Does |
|---|---|
| `nuko` | Posts a chain of nuko emotes with a random-length middle section |
| `füße` | Mentions a specific (hardcoded) user |
| `sex` | Posts a YouTube video |
| `king [member]` | Crowns yourself or a mentioned member King, with a special reply if you crown the bot |

### Moderation

| Command | Does | Requires |
|---|---|---|
| `kick <member> [reason]` | Kick a member | Kick Members |
| `ban <member> [reason]` | Ban a member | Ban Members |
| `unban <user> [reason]` | Unban by ID or exact username | Ban Members |
| `timeout` / `mute <member> <duration> [reason]` | Time out (e.g. `10m`, `2h`, `1d`; max 28 days) | Moderate Members |
| `untimeout` / `unmute <member> [reason]` | Remove an active timeout | Moderate Members |
| `warn <member> [reason]` | Warn a member and record it | Moderate Members |
| `warnings` / `warnlist <member>` | List a member's warnings | Moderate Members |
| `clearwarnings <member>` | Clear a member's warnings | Moderate Members |
| `role add` / `role give <member> <role>` | Give a member a role | Manage Roles |
| `role remove` / `role take <member> <role>` | Take a role away from a member | Manage Roles |
| `role list [member]` / `role [member]` | Show a member's roles, highest first (default: yourself) | Manage Roles |
| `purge` / `clear <amount> [member]` | Bulk-delete messages (1-100) | Manage Messages |
| `slowmode <seconds>` | Set the channel's slowmode (0-21600) | Manage Channels |
| `lock` / `unlock [reason]` | Block/restore @everyone sending in the channel | Manage Channels |
| `modlog` / `modlog set #channel` / `modlog disable` | Show/set/disable the mod-log channel | Manage Server |

- Each command requires its permission on the caller; kick/ban/timeout/purge/slowmode also
  require the same permission on the bot, and `lock`/`unlock` require Manage Roles on it.
  Commands acting on a member enforce role-hierarchy checks so members can't act on others
  with an equal or higher role.
- Every action is recorded to `logs/kurisu.log` and to the mod-log channel if one is
  configured — so ephemeral slash actions are still traceable.
- `lock`/`unlock` snapshot each channel's exact pre-lock permission state (persisted, so it
  survives restarts) and restore what was there before, rather than blindly resetting it.
- `role add`/`role remove` take the role as the rest of the line, so a multi-word name
  needs no quotes (`.role add @someone Server Booster`) — the name must match exactly,
  case included, and a role mention or ID works too. `@everyone`, roles managed by a bot
  or integration, the boost role, the server owner's roles, and any role at or above your
  own (or the bot's) top role are all refused.
- The `/` versions of these commands are hidden from members who lack the required
  permission, by default (Discord may still let a server admin re-enable a hidden command for
  specific users/roles via Integrations).

### Leveling

Members earn 15-25 XP per message (5 min cooldown to prevent spam farming), with an
announcement on level-up. Per-member message counts reset monthly. Text channels, voice
channels, categories, and threads can be excluded from leveling entirely — messages there
earn no XP and aren't counted at all; excluding a category excludes every channel under it,
and excluding a text channel excludes its threads. A forum channel can't be excluded
directly — exclude its category or its individual threads.

| Command | Does | Requires |
|---|---|---|
| `rank` / `level [member]` | Level, XP, server rank, and messages sent today | — |
| `leaderboard` / `lb` / `top [count]` | The server's top members (`count` 1-9, a 3x3 grid) | — |
| `resetxp <member>` | Clear a member's progress | Moderate Members |
| `setxp <member> <amount>` | Set a member's XP directly | Moderate Members |
| `xpignore` | List channels/categories/threads excluded from earning XP | Manage Server |
| `xpignore add <channel/category/thread>` | Exclude it from leveling | Manage Server |
| `xpignore remove <channel/category/thread>` | Re-include a previously excluded target | Manage Server |

### Economy

A simple bits currency, tracked per server.

| Command | Does | Requires |
|---|---|---|
| `payday` / `daily` | Collect 100 bits once every 20 hours, +25 bits per consecutive day (capped at day 7, 250 bits/day); claiming again within 48 hours of the last one extends the streak, a later claim resets it; shows the new balance, server rank, and streak, or the time remaining if already claimed | — |
| `balance` / `bal [member]` | Check bits without claiming | — |
| `richest [count]` | The server's top bit holders (`count` defaults to 10, max 25) | — |
| `give <member> <amount>` | Transfer bits to another member | — |
| `coinflip` / `cf <amount>` | Bet bits on a coin flip (10-1000 bits) | — |
| `slots <amount>` | Bet bits on the slot machine (10-250 bits); triples pay out up to 150x, exact pairs push | — |
| `setbits <member> <amount>` | Correct a member's balance | Moderate Members |

### Stats

Passively tracks server activity — messages, words/chars, reactions given/received, voice time,
and member joins/leaves — in a local SQLite database (`stats.db`, path configurable via
`STATS_DB_PATH`), keeping full history rather than a rolling/reset counter.

| Command | Does | Requires |
|---|---|---|
| `stats` / `stats server` | Server overview: totals + averages per day/week/month/year, active members, a ▲/▼ trend, top posters with %, and totals for words/reactions/voice | — |
| `stats user [member] [n]` | One member's profile: total, averages, % of server, server rank, active days, busiest hour, words/message, reactions given/received, voice time, top channels | — for yourself; Manage Server for another member |
| `stats top [period] [n]` | Top posters + % distribution; `period` is `week`/`month`/`year`/`all` | — |
| `stats channels [period] [n]` | Busiest channels, counts + % share | — |
| `stats activity [period]` | Peak hour/weekday summary plus an hour×weekday heatmap image | — |
| `stats voice [period] [n]` | Top members by voice time | — |
| `stats growth [period]` | Joins/leaves/net alongside message activity | — |
| `stats wrapped [member] [year]` | Kurisu Wrapped: a member's year as a 5-page story (messages + rank, channels, activity, voice/reactions, image card) | — for yourself; Manage Server for another member |
| `stats serverwrapped [year]` | Kurisu Wrapped for the whole server: totals, top posters/channels, busiest month/day, growth, image card | — |
| `stats quietest [n]` | Least-active members over the last 30 days | Manage Server |
| `stats backfill [days]` | Seed history from existing message logs | Manage Server |
| `stats reset confirm` | Erase all of this server's stats | Manage Server |

`n` (on `user`/`top`/`channels`/`voice`/`quietest`) controls how many rows to show — defaults
to 5, capped at 25.

`stats wrapped` / `stats serverwrapped` are a Spotify-Wrapped-style yearly recap, in German with
Kurisu commenting on each page. With an `ANTHROPIC_API_KEY` configured, Claude (`claude-fable-5-2`, on trial)
writes those comments for the member's actual numbers, in the voice of the hand-written variants
in `assets/wrapped/lines.json`. Sent to the Anthropic API are aggregate numbers, the member's
display name or the server name, and the names and IDs of the story's top channels (and, for the
server story, of its top posters) — never message content. Without a key, on any API failure, or past 100 generations per
server per 24 hours, the hand-written variants are used instead — per page section if only one
comment is unusable. A generated story's text is kept for 24 hours, so reopening it is free and
reads the same. `year` defaults to
the current year (shown as "bis jetzt") and covers that whole calendar year. The story is five
pages flipped with ◀/▶ buttons (only the invoker can use them; they stop working after 5 minutes
idle), and the last page is an image card. Via `/` the story is private and the last page has a
one-time "Im Kanal teilen" button that posts the card publicly; via `.` the story is public, so
there's no share button. Busiest hour/weekday are shown in Europe/Berlin time (stored data stays
UTC). Covering a full year needs history from before the bot joined, so run `stats backfill` with
no `days` first; reactions, voice time and joins/leaves can't be backfilled and only count from
when tracking started.

`stats backfill` with no `days` scans the entire server — every readable text/announcement
channel, thread (active and archived, including forum posts), and voice/stage channel's text
chat — full history, which is rate-limit-safe but can take a while on a large server; pass
`days` to limit it to a recent window instead. It seeds everything from before the exact moment
live tracking started for this server, so the partial day collection began on is captured too,
not just full days. It's idempotent: re-running (e.g. after inviting the bot to more channels)
only replaces its own previously-seeded data, never live-tracked data.

`stats reset` wipes all of a server's stats (messages, reactions, voice, joins/leaves, backfill
history) — irreversible, so it no-ops with a warning unless run as `stats reset confirm`. Unlike
every other command/argument in the bot, `confirm` must be lowercase exactly — `Confirm` or
`CONFIRM` just re-shows the warning. Existing databases migrate automatically on the first launch
after an update, but `stats reset confirm` (or a fresh `stats.db`) gives the cleanest numbers
after a stats-schema change like this one.

### Verification

Role-gated verification: members holding the configured "granter" role can hand out the
configured role with `verify` — no moderator permission needed. The bot needs
`Manage Roles`, with its top role above the granted role. On a successful `verify`, the bot
also posts a German welcome greeting pinging the member in the configured welcome channel
(`verification welcome set #channel` / `verification welcome disable`), if one is set.

| Command | Does | Requires |
|---|---|---|
| `verify <member>` | Give the member the configured role | the granter role |
| `verification` | Show the current configuration | Manage Server |
| `verification granter <role>` | Set the role allowed to use `verify` | Manage Server |
| `verification target <role>` | Set the role `verify` assigns | Manage Server |
| `verification welcome` | Show the welcome channel | Manage Server |
| `verification welcome set <channel>` | Set the channel newly-verified members are welcomed in | Manage Server |
| `verification welcome disable` | Stop welcoming newly-verified members | Manage Server |

### Cerberus

Automated detection of raid/spam behavior, reacting faster than a human mod can (or when
none are online). Ships **in shadow mode by default**: it detects and alerts, but takes no
action until a mod runs `.cerberus mode active`. Detects:

- **Pattern A (sleeper raid/scam bursts):** an account posting in 4+ distinct channels within
  20 seconds while mentioning a mentionable role holding the greater of 25 members or 30% of
  the server (auto-detected as "high-value" — no manual role list to maintain;
  `@everyone`/`@here` always counts).
- **Pattern B (flooding):** 5+ messages in 5 seconds, or 10+ in 30 seconds, from one account.
- **Duplicate-content wave:** the same link/image/text posted by 3+ distinct accounts within
  60 seconds, even when each account individually stays under its own threshold — catches
  raids that spread load thin across many accounts.

Response (in active mode) is always a **1-hour timeout, then delete, then alert** — never an
outright ban, to bound the damage of a false positive. A failed timeout (e.g. the account's role
sits above the bot's) produces a loud, distinct alert rather than failing silently.

If 2+ accounts independently trip Pattern A, or 3+ post duplicate content, within 60 seconds
of each other, cerberus also triggers a temporary **lockdown**: `@everyone` loses send
permission in every text channel (any configured protected role(s) keep it), auto-lifting
after 15 minutes unless it's a repeat trigger within the last hour, in which case it stays
locked until a mod runs `.cerberus unlock`. Every channel's exact pre-lockdown permission
state is snapshotted first and restored exactly on lift; lockdown state is persisted, so a
restart mid-lockdown resumes correctly.

All cerberus commands require `Manage Server` (or the bot owner):

| Command | Does |
|---|---|
| `cerberus` / `cerberus status` | Show the current configuration and status |
| `cerberus mode <shadow\|active>` | Switch between alert-only and enforcing |
| `cerberus setlog #channel` | Set the alert channel |
| `cerberus exempt add/remove/list <role\|member>` | Exempt roles/members from all checks |
| `cerberus protectedrole add/remove/list <role>` | Roles that keep send permission during lockdown |
| `cerberus unlock` | Lift an active lockdown |
| `cerberus assess [on\|off]` | Toggle the advisory Claude assessment on alerts (bare: show the state) |

Bots, the server owner, and members with Manage Messages or Administrator are always
exempt, in addition to the configured exempt list.

**AI assessment (opt-in, off by default).** With `.cerberus assess on` and an
`ANTHROPIC_API_KEY` configured, each detection alert gets a second opinion from Claude
(`claude-opus-5-5`): a verdict (likely scam / spam / raid / benign / unclear), a confidence and a
one-line reason, added to the alert embed as a field marked "advisory only" a few seconds after
the alert is posted. It never takes, changes or delays any action — timeout, delete and alert run
exactly as without it, and a failed or refused assessment just leaves the alert as it is. Turning
it on means a detected member's flagged messages (up to 10, 500 characters each) and at most one
attached image are sent to the Anthropic API. Capped at 5 assessments per server per 10 minutes;
identical content posted by several accounts during a wave is assessed once and the verdict
reused. `cerberus status` shows whether it is on.

Known v1 limitations: webhook messages are safely ignored rather than acted upon (a webhook
can't be timed out); detection thresholds are fixed constants, not yet per-server tunable.

### Palantir

Total surveillance logging: every join/leave, message edit/delete, role/nickname change,
mod action, channel/role/server-structure change, voice move, and invite create/delete is
streamed as an embed to a configured log channel, split into independently mutable
categories:

| Category | Covers |
|---|---|
| `members` | Joins (with account age and, if the bot has Manage Server, the invite used), leaves, nickname changes |
| `messages` | Edits, deletes, and bulk deletes |
| `roles` | Role create/delete/edit; a member's roles changing |
| `voice` | Voice channel join/leave/move (mute/deafen ignored) |
| `modactions` | Ban/kick/timeout and moderator role grants, attributed via audit log |
| `invites` | Invite created/deleted |
| `server` | Channel create/delete/edit, emoji changes, server settings |
| `tickets` | Ticket opened, mod reply, user follow-up, closed — names the replying moderator |

- Message edits/deletes show the pre-change content from palantir's own disk-backed cache,
  capped at 20,000 messages and 14 days per server, oldest evicted/expired automatically —
  not a config option.
- Only real user edits are logged: an update whose `edited_timestamp` is missing or older
  than two minutes (link unfurls, embed refreshes of old messages, pin flags) is ignored.
- Ban/kick/timeout/role-grant actions are attributed to the responsible moderator by name
  via the audit log (requires the *View Audit Log* permission); ban/unban still log
  (unattributed) without it. A deleted message likewise names the moderator who removed it
  when a mod deletes another member's message (best-effort via the audit log).
- Attachment archiving is a runtime toggle, default off: when on, attached files are
  downloaded to `palantir_attachments/` on post and re-uploaded on delete so they survive
  Discord's CDN URL expiry, instead of a possibly-expired URL. Files over 8 MiB are skipped
  and logged as a URL only.

All palantir commands require `Manage Server`:

| Command | Does |
|---|---|
| `palantir` / `palantir status` | Show the current configuration |
| `palantir setchannel #channel` | Set the log channel (also turns logging on) |
| `palantir enable` / `palantir disable` | Resume / pause logging — the channel is remembered across a pause |
| `palantir mute/unmute <category>` | Suppress/resume one category |
| `palantir archive <on\|off>` | Toggle attachment archiving |

### Captions

Overlays text onto a fixed base image at pre-defined regions — one command per image, so
adding a new image later is a new command, not a change to an existing one.

| Command | Does |
|---|---|
| `makima <text1>` | Caption the Makima image with text |
| `denji <text1>` | Caption the Denji image with text |
| `nanachi <text1> <text2>` | Caption the Nanachi image (right bubble, left bubble) |
| `csm <text1> <text2>` | Caption the CSM image (`text1`, `text1?`, then `text2`) |

A command with a single text field takes the rest of the message as that field, so multi-word
text needs no quoting with either `.` or `/` (e.g. `makima`, `denji`). A command with more than
one text field (e.g. `nanachi`) needs quotes around multi-word text with `.` (`.nanachi "Serves
you right." "Your ambition ends here."`) since there's no other way to tell where one field ends
and the next begins; `/` never needs quoting since each field is its own option. Text is
auto-wrapped and shrunk to fit its region (200 characters max per field); a template with a
missing/unreadable base image replies with an error instead of crashing.

Each image's blank text area is defined in code as a `Region(box=(x1, y1, x2, y2))` in
`cogs/captions.py` — **two pixel points**, not four independent values: `(x1, y1)` is the
region's top-left corner and `(x2, y2)` is its bottom-right corner, both measured from the
image's own top-left origin `(0, 0)`. Adding a new image means getting these corners (one
`Region` per bubble) and adding a new `Template` + thin command function alongside
`MAKIMA`/`makima`.

To prep a base image that still has dialogue text in its speech bubble(s), use
`scripts/detect_bubble.py`:

```bash
python scripts/detect_bubble.py list <input.png>
python scripts/detect_bubble.py erase <input.png> <output.png> <index> [index ...]
```

`list` ranks bright connected regions by area — the actual bubble(s) stand out but so can other
bright clutter (e.g. a page's own margin, eye highlights), so check the printed box against the
image before picking indices. `erase` erases the dialogue text inside the chosen bubble(s) (any
dark ink fully enclosed by that bubble's own pixels, leaving its outline intact) and prints one
`Region(box=...)` per index in the order given — pass multiple indices for a multi-bubble image
like `nanachi`. Review the output image before wiring it into a `Template`.

### AI Detect

`.aicheck` / `/aicheck [url]` estimates whether an image is AI-generated, via the Sightengine
`genai` model — attach an image, pass a URL, or reply to an image message (25 MB max).
Right-click a message → **Apps** → **Check if AI** does the same without a command. Results (a
percentage + verdict) always post publicly. Requires `SIGHTENGINE_API_USER` /
`SIGHTENGINE_API_SECRET` in `.env` (a free account at [sightengine.com](https://sightengine.com));
without them, the command replies that detection isn't configured instead of scoring. It's a
probabilistic estimate, not proof.

### Trace Anime

`.trace` / `/trace [url]` reverse-searches a screenshot against trace.moe's scene index — attach
an image, pass a URL, or reply to an image message (25 MB max). Right-click a message →
**Apps** → **Trace anime** does the same without a command. Results (always posted publicly)
show the anime title, episode, timestamp, similarity, a scene thumbnail, a muted preview clip
when small enough to upload, and up to two runner-up matches; a match below 87% similarity is
flagged as low confidence. Adult titles have their thumbnail/clip hidden outside age-restricted
channels. Works anonymously; an optional `TRACE_MOE_API_KEY` in `.env` raises trace.moe's rate
limit.

### AniList

| Command | Does |
|---|---|
| `anime <title>` | Look up an anime on AniList |
| `manga <title>` | Look up a manga on AniList |

Both take the rest of the message as the title, so multi-word titles need no quoting under `.`
(e.g. `.anime steins gate`). Results (always posted publicly) show the title, score, format,
episode/chapter count, status, genres, and cover art. Adult titles have their cover hidden outside
age-restricted channels. No API key needed — AniList's GraphQL API is public and unauthenticated.

### Summary

`/summary` is open to every member and replies privately (only you see it); `.summary` stays
Manage Server / bot owner only and replies publicly in the channel. Either way it summarizes the
current channel's last 2 hours or last 100 messages by default, whichever is smaller — bot
messages are skipped (fewer than 5 non-bot messages in the window and it declines), and the
summary is written in whatever language the conversation was in. Powered by Anthropic's
`claude-opus-5-5`; requires `ANTHROPIC_API_KEY` in `.env` — without it, the command replies that
it isn't configured instead of running.

Mods and the bot owner can optionally pass `hours` (1–24, out-of-range values are clamped), e.g.
`.summary 6` or `/summary hours:6`; the window then covers up to 500 messages instead of 100.
Very long windows may drop the oldest messages to stay within the transcript size cap; the
embed's footer says how many were truncated. Other members who pass `hours` get a hint and no
quota is used.

Non-exempt members (everyone but Manage Server/bot owner, who have no limit) are capped at 1
summary per 12 hours and a server-wide 10 per 24 hours, both rolling windows rather than a
fixed reset time. As with [Catchup](#catchup), a run that fails before reaching the model is not
counted, while one that reached it but produced nothing usable (a refusal, an empty answer, a
timeout) is. The embed's footer shows usage as `N/10 (24h)` for non-exempt runs and names the
model that answered. Only one summary can run per channel at a time, plus a
60-second per-channel cooldown. Can be disabled per server with `.feature disable summary` (which
also disables [Catchup](#catchup)). Note:
invoking it sends the channel's recent content (and, if chat memory is on, Kurisu's notes about
the server and the members in it, see [Chat](#chat)) to the Anthropic API, and each call costs a few
cents.

Images are part of the summary: the newest up to 6 images in the window are sent to the model
along with the text, so it can say what people were reacting to; the footer shows how many were
included. Never sent are spoilered attachments, anything in an age-restricted channel (or a
thread whose parent can't be resolved), and images that are too large (over 8 MB, or over
40 megapixels for JPEG / 8 megapixels for other formats) — those appear to the model only as a
filename, as all images did before. Images are downscaled before sending.

### Catchup

`/catchup` tells you what happened in the current channel since your own last message there,
looking back at most 24 hours and 500 messages; if you haven't written in that window, it covers
the whole window. The reply is private (only you see it) and has two parts: first what was
addressed to you — messages that mention you or reply to one of yours, even with the ping turned
off — then a summary of the rest by topic. `@everyone`, `@here` and role mentions don't count as
addressed to you, and bot messages are left out, as in `/summary`. `.catchup` is Manage Server /
bot owner only and replies publicly in the channel.

If next to nothing happened (fewer than 5 messages and none addressed to you), it says so —
with how long ago your last message was, if you wrote in the window — without calling the API or
using quota. A single message
that pings you is enough for a run.

Members get 5 catch-ups per rolling 24 hours per server, and a server gets 50 in total per
rolling 24 hours; Manage Server and the bot owner have no limit and their runs count toward
neither. The embed's footer shows your usage as `N/5 (24h)`. A run that fails before reaching
the model (bad API key, Anthropic rate limit, connection or service error) is not counted; one
that reached it but produced nothing usable (a refusal, an empty answer, a timeout) is, since
that call may already have been billed. Only one catch-up per member runs at a time, and one
member's run never blocks another's. Images are handled exactly as in [Summary](#summary) (newest up to 6;
none from spoilers or age-restricted channels).

Powered by `claude-opus-5-5`; requires `ANTHROPIC_API_KEY`. It is part of the summary feature, so
`.feature disable summary` turns it off too. Note: like `/summary`, invoking it sends the
channel's recent content and the matching chat notes to the Anthropic API, and each call costs a few cents.

### Explain

Right-click (or long-press) a message → Apps → **Explain image**. Kurisu explains what the image
shows — and, for a meme, reference, screenshot or chart, what the point is — in a reply only you
can see, written in your Discord client's language (German if unknown). It uses the message's
first image attachment (spoilered ones included, since the reply is private), otherwise the first
embed image or thumbnail; the message's text is sent along as context. Server-only.

Powered by `claude-opus-5-5`; requires `ANTHROPIC_API_KEY`, and replies that it isn't configured
without it. Members are limited to 5 explanations per hour, and each server to 30 per 24 hours
(rolling windows; Manage Server and the bot owner are exempt, and a failed call doesn't count).
Can be disabled per server with `.feature disable explain`. Note: using it sends that image and
the message's text to the Anthropic API.

### Chat

| Command | Does |
|---|---|
| `ask <question>` | Ask Kurisu something, e.g. `/ask question: why is the sky blue?` or `.ask why is the sky blue?`. `/ask` has an optional `image`; with `.ask`, attach it to the message. |

Kurisu answers in a few sentences, in her own voice and in the language you asked in. The answer
is public, on `/` as well as `.`; since a `/ask` question is only visible to the asker, she opens
such an answer by working the question into her first sentence, in her own words, so everyone
can follow, and says briefly what an attached image shows. **Reply to her answer to keep
talking** — anyone can, not just the person who asked. A conversation holds up to 8 questions and
their answers; after that she asks for a fresh `/ask`. Replying to an older answer branches off
from that point. Her answers ping nobody. Between conversations she remembers only her notes
(see Memory below).

**Channel context.** When a conversation starts (`/ask` or `.ask`, not a reply), she reads the
last 30 messages of the channel from the past two hours, text only, so a question like "what do
you think of that?" makes sense to her. Other bots' messages are left out. Without the Read
Message History permission she answers without it.

**Memory.** Kurisu keeps short notes (up to 200 characters each) about the server and about
individual members, and takes them herself: at most one per answer, and only from what a member
said in their own message, about themselves, about the server, or about another member. She is
told to keep it harmless (preferences, nicknames, running jokes), to leave out health, politics,
religion, sexuality, money, addresses, real names and the like, and to note about another member
only harmless lasting things (a nickname others use, a shared hobby, a role in the community),
since hearsay stated as fact is what gossip looks like; that is an instruction to the model, not
a filter, so mods should look at the list now and then. What the code itself guarantees is
narrower: a note filed under a member comes from that member's own message, or, for a note about
someone else, she has to name that person, and it is stored only if the code can tell for sure
who is meant: the name (as she is shown it, `@` and case aside) belongs to exactly one member who
took part in the conversation (the asker, the authors in the channel context, anyone who replied)
or is mentioned in the message she answers, and to no one else on the whole server; a member the
message mentions is known by the mention, so a namesake elsewhere doesn't matter then, but two
mentioned members of the same name do. The member must still be on the server, not a bot and
not opted out (`/mynotes optout`); otherwise nothing is stored. Such a note is
filed under the person it is about, so they see it in `/mynotes` (marked as from another
member's message), can delete it there and can correct it by telling her; it counts towards the
daily limit of the member who said it. When a message mentions a member, their notes come along
with it, as when a member joins the conversation, so she doesn't note again what is already
there; she can't replace those notes from someone else's message. No note at all, whether filed
under the server, the writer or another member, may name a member who opted out. While anyone on
the server has opted out, every note that would be stored first goes through a check:
`claude-fable-5-2` at low effort gets the note, the message it was taken from (with the writer's
display name) and the conversation around it, and a numbered list of the opted-out members still
on the server (the note's own subject aside) with all their names, and decides whether the note
names or plainly refers to one of them, by a name, a short form, a nickname derived from one or
what the messages show; an ordinary word that only equals a name doesn't count (a member called
"Tea" doesn't block "likes tea"), and when unsure it blocks. For a note she wrote while answering,
"the conversation around it" is what that request already sent: the earlier messages and answers
of the conversation and, on its first question, the recent channel messages she was shown, the
newest of it up to about 4000 characters in all; for an overheard note it is the line it cites (and the
subject's line). Its answer decides, also against a literal match on a name it was shown; a name
that matches literally but only appeared while the check ran (added, changed, or a member back on
the server) drops the note. If the check can't be asked (no API key, an error, a timeout, an
unusable answer), the code drops any note that contains one of those names, as they were or are
now, as a whole word (names shorter than 3 characters aside). The notes she writes while answering
in one server are checked and stored one after another, in the order she wrote them, so an older
statement can't overwrite a newer correction; a new question there waits for them before she
reads her notes (at most 35 seconds, then she answers without the pending one). "All their
names" are a member's current display name, account name and global name, the names they gave
with `/mynotes names`, the names a mod added in kurisu-web, and earlier display, account and
global names the bot saw them change while opted out (the last 10). For a while after a restart,
until Discord has sent the full member list, every opted-out member counts as present with their
stored names, and a note is held back if one of them has no name known at all. Each check is one
small request per note, shows up as `Chat/names` in the usage statistics, and sends those names
to the Anthropic API. A note filed under the server can still talk about someone in a way the
check misses, or be nonsense a member talked her into. She may also correct herself: when a member contradicts a note about them ("my favourite is
Ina, not Kronii"), she replaces that note instead of adding a second one. The code allows this
for any note about the member she is answering, a mod's note included (a mod's note counts like
hers; mods delete or adjust what they disagree with), and never for a server note or a note
about someone else; the note keeps its number,
and a note she took earlier in the same conversation is shown to her again with the next
message, so "no wait, Ina" as a reply corrects it too. A note a mod edits while a conversation
runs reaches her the same way, with its new text,
and a replacement counts towards the daily limit like a new note. Every note keeps a record of
the last mod who entered, edited or approved its text, also after she replaces it; `/memory
list`, `/mynotes` and kurisu-web show it. What she replaces a note with is
again the model's decision, so a member could talk her into overwriting a correct note about
themselves with nonsense, or a message in the channel could try to; she is told to ignore
such requests, and `/mynotes` shows a member what she currently has. At most 5 notes per member
per 24 hours are taken from one member's messages. There is no limit on how many notes are
kept and nothing is deleted automatically. One request carries at most about 60,000 characters
of notes: past that a conversation gets the newest notes about the server and the members taking
part and leaves the oldest out (a mod's note has no priority), and a review (see Tidying up)
reads the oldest; nothing is deleted for it. kurisu-web shows how close a server is to that.

**Listening.** Where memory is on she also listens on her own, unless a mod turns that off:
at most once every 6 hours per server. Nothing is counted in the meantime: once 6 hours have
passed since the last run, she reads the eligible channels back over the last 6 hours every 30
minutes, and only when they hold at least 20 usable lines (messages of members with text,
opted-out members left out, a member's repeated identical message once) does the run go ahead;
a check that finds fewer costs nothing but the reads and is tried again 30 minutes later. A run uses
the newest messages (up to 100 each, 200 from the busiest, text only, a member's repeated identical messages only once) of the public channels that were active, busiest
first, up to 10 channels and about 60,000 characters in all, and may keep up to 2 notes from them, under the same rules and the same daily
limit per member as above. "Public" means a text channel `@everyone` can see (reading its history is only required of her, so a server that hides history from unverified members still counts); she never
listens in age-restricted or private channels (or anywhere on a server that is age-restricted
as a whole), threads or voice-channel chats, nor in a channel a mod excluded. Each run sends that stretch of chat, plus the notes she already has about the
people in it, to the Anthropic API — messages from members who never talked to her included.
A member who doesn't want that runs `/mynotes optout`: their messages are then left out before
anything is sent. What she read is not stored; an overheard note records the channel and whose
message it came from. A note about a member is filed under the author of the message it cites,
or, when it is about someone else, under the author of another line she points to in the same
stretch (who must still be on the server and not opted out; an opted-out member's lines are never
in it anyway, and nothing is kept when another writer in the stretch or any other member of the
server has the same name, since she points to a line by whom she thinks is meant), and only if
it quotes the cited message; no overheard note may name an opted-out member either (the same check as above, for each of the up to 2 notes, which sees the cited line and, for a note about someone else, that person's line; a blocked note frees no place for a third); what the note then says is the model's wording, so a member
could still try to talk her into noting nonsense about whoever wrote a nearby line — the same
caveat as above, and a reason for mods to look at overheard notes now and then. An automatic run
whose request fails on a timeout, an API error or a rate limit is tried once more 30 minutes later,
so a server gets at most 4 runs plus 4 retries a day; not after a refusal or an unusable answer,
since asking again would only pay for the same result. The runs show up as `Chat/listen` in the usage statistics; one costs very
roughly 20 to 30 cents on a busy server. Two things are on trial since 2026-12-07: reading every
active channel instead of the two busiest, and `claude-fable-5-2` every 6 hours instead of
`claude-opus-5-5` every 3.

A mod can also start a run at once with `memory listen now` (or the "Listen now" button in
kurisu-web) instead of waiting for the 6 hours. It reads the channels the same way, keeps the 10
with the most usable lines in the last 6 hours (200 from the busiest, 100 from each of the others)
and needs only 5 usable lines instead of 20; with fewer nothing is sent. Everything else
applies as above: memory and listening must be on, excluded channels and opted-out members stay
out, the same character limit. A manual run counts as a regular one (the next automatic run comes
6 hours later at the earliest), costs the same (very roughly 20 to 30 cents on a busy server), and
there is at most one per server every 15 minutes, and none while a run is going on.

Every run that went ahead (automatic or manual) is logged with her notes in `chat_memory.json`,
the last 200 per server: when, how it was started, how it went, how many lines it read and which
notes it kept. kurisu-web shows that log as a report for the last 1 to 30 days — runs, lines,
notes, what became of those notes since (still hers, edited by a mod, or deleted), and the
`Chat/listen` API calls, tokens and estimated cost per day and per kept note. Its channel list
shows, per channel, the usable lines of her last read and how far a run would read there.

**Tidying up.** Notes pile up over time, overlap or contradict each other. kurisu-web's Memory
page suggests how to clean them up, and a mod applies or dismisses each suggestion with a click;
nothing is changed without that click, and there is no "apply all". Two rules are checked every
time the page loads, at no cost: notes about the same member (or the server) that say the same
apart from case, spacing and a full stop, exclamation or question mark at the end (the newest
stays; a mod's note counts like any other), and the notes about a member who has left the server (only once Discord has sent the
full member list, so nobody present is mistaken for gone). On top of that a mod can start a review
of all notes on the page (past the size limit above it reads the oldest ones): `claude-fable-5-2` at medium effort, at most once an hour per server (5
minutes after a review that failed). It suggests merging notes that belong together, resolving a
contradiction into the current state, rewording an unclear note, or deleting one that should never
have been kept, each with a short reason; at most 12 per review, and often none. A suggestion
disappears as soon as a note it names is changed or deleted, and a dismissed one stays hidden
until then. Applying a rewrite keeps the oldest note's number and date and deletes the others. For
notes about a member the result keeps where it came from, so she can still correct it when the
member contradicts it later; a rewritten server note counts as entered by the mod who applied it.
Either way the note records that mod as the last one who adjusted it. Contradictions are resolved
newer over older, otherwise by what the notes say; a mod's note counts like hers. A review sends
every note of the server to the Anthropic API and shows up as `Chat/tidy` in the usage statistics.

When a conversation starts she is given every note about the server and about the members
taking part (the asker, the authors in the channel context, and anyone who replies later) and
decides herself which ones matter. She uses them in her public answers; she is told not to
recite them on request. Mods (Manage Server, bot owner) manage the notes:

| Command | Description |
|---|---|
| `memory` | Whether memory is on and how many notes there are |
| `memory list [member] [page]` | Show the notes with number, subject, origin (whose message, or the mod who entered it, and the mod who last adjusted it) and date. Slash only, so only you see them |
| `memory add [member] <text>` | Enter a note about the server, or about a member (on `.`, mention them or give their ID) |
| `memory edit <number> <text>` | Replace a note's text. It then counts as entered by you; an overheard note keeps the channel it started in |
| `memory forget <number>` | Delete one note |
| `memory forget-member <member>` | Delete every note about one member (`.memory forget-member <ID>` also works for someone who left) |
| `memory clear confirm` | Delete all notes of this server |
| `memory off` / `memory on` | Stop or resume reading and taking notes (listening included); existing notes are kept |
| `memory listen` | Whether she listens in public channels, and which ones are excluded |
| `memory listen off` / `memory listen on` | She only takes notes when someone talks to her / she also listens (the default) |
| `memory listen exclude <channel>` / `memory listen include <channel>` | Keep her from listening in one channel / undo that |
| `memory listen now` | She reads the active public channels now and may take notes (at most once every 15 minutes, needs at least 5 lines; costs as much as a regular run). Private on `/` |

Every member can look at and delete what she has noted about them:

| Command | Description |
|---|---|
| `mynotes` | The notes about you on this server, each marked when it was overheard, came from another member's message or was adjusted by a mod. Slash only, so only you see them |
| `mynotes forget <number\|all>` | Delete one of the notes about you, or all of them |
| `mynotes optout` / `mynotes optin` | She skips your messages when she listens in public channels and notes nothing others say about you (no note that names you is kept) / undo that. Notes she already has stay until you delete them, and she still takes notes when you talk to her. Opting in deletes the names kept for your opt-out |
| `mynotes names [names]` | While you are opted out: other names no note may call you by (nicknames, short forms), comma separated, up to 10, each 3 to 32 characters, no mentions or ids (15 digits or more in a row); replaces your list, `none` clears it, without an argument it shows the list. These names are sent to Claude (the Anthropic API) to check notes against, and the server's moderators can see them (in kurisu-web, with the names a mod added and earlier names the bot saw on you). Slash only, so only you see the answer |

`/mynotes` also says whether she listens on this server and how to opt out of that and of notes from what others say about you; to an opted-out member it points to `/mynotes names`.

`/summary` and `/catchup` read the notes too, when chat and its memory are on: the notes about
the server and about the members who wrote in the summarised stretch go along, only so that
nicknames and running jokes are understood. They never create notes, and the summary is told
not to repeat them.

Numbers are never reused. A change applies to conversations started afterwards; a running one
keeps the notes it started with. Notes are stored unencrypted in `chat_memory.json`, per server,
each with the Discord user ID it is about, and stay until a mod or the member deletes them, also
after the member leaves.

Mods can do all of this in the web dashboard too (kurisu-web, "Memory" tab): the web API lets
members with Manage Server and the bot owner list, add, edit and delete notes and switch the
memory and the listening on or off, exclude single channels from listening (or include them
again, also one that was deleted since), start a listening run at once, and tidy up the notes
(see above). The bot checks that right in Discord on every such request.

**Web search.** When a question needs current facts (weather, news, prices, …), she may search
the web for it — normally once per question, and she decides herself whether it is needed. The
sources (up to two links, shown as site names) appear in small print under the answer. Each
server gets 40 searches per 24 hours (rolling; everyone's searches count, Manage Server and the
bot owner included), and every search that runs counts, including the rare second one in a
single question. A search slot
also stays used when the answer then fails: after a search has run, or when the model refused,
answered with nothing, or timed out. Once the 40 are used up she answers without searching and
says so when she would have needed to.

One image per question is passed along (the first usable, non-spoilered attachment). She keeps
seeing the newest 4 images of a conversation in later answers; older ones she only knows were
there. Like the conversation itself, they are held in memory only. Not available in age-restricted channels, nor where Kurisu can't
tell whether a channel is one (for example a thread whose parent channel she hasn't cached).

Conversations themselves are kept in memory only and are never written to disk (her notes are
the one thing that outlives them): a bot restart or
`.cog reload chat` ends every open conversation, an answer older than 24 hours can no longer be
continued, and a reply to such an answer is simply ignored.

Powered by `claude-opus-5-5`; requires `ANTHROPIC_API_KEY`. Each question, including each reply,
counts: members get 20 per 24 hours and each server 200 per 24 hours (rolling windows; Manage
Server and the bot owner are exempt). A question the model refused, answered with nothing, or
timed out on still counts; one that failed before reaching it does not. When a reply can't be
answered (limit reached, conversation full, the service is down), she says so at most once every
10 minutes per member and otherwise stays quiet. Her voice is the tracked file
`assets/chat/persona.md`; edit it and restart (or `.cog reload chat`) to change how she sounds.
Can be disabled per server with `.feature disable chat`. Note: a search sends her query to
Anthropic's web search, and using chat at all sends the question, the attached image, the asker's
display name, the conversation so far, the recent channel messages described above (with
their authors' display names) and her notes about the server and the members taking part to the
Anthropic API. While someone on the server has opted out, a note she is about to keep goes there
too, with the message it came from, the part of the conversation that request already held, and
all names of the opted-out members (see Memory).

### Story

The server plays one story together: Kurisu narrates one chapter per day in a channel of its
own, and the members vote with buttons on how it goes on. A season is a few rounds long and ends
with a final chapter.

| Command | Does | Requires |
|---|---|---|
| `story` / `story status` | The current round, its times and your own vote; with `/` also the open round with its buttons, shown privately to you (so a round whose message was deleted can still be voted on), with `.` only text and a link | — |
| `story vorschlag <text>` | Propose an action for option D, checked before it counts (slash only; needs the verification role if one is set) | — |
| `story optout` | Stop appearing as a character; tells you what is sent to the API (slash only) | — |
| `story optin` | Appear as a character again, also if you opted out of chat's memory (slash only) | — |
| `story besetzung` / `story besetzung zeigen` | Who plays along, with their roles (nobody is pinged); never who has opted out, and no names at all while the bot can't tell who has | — |
| `story besetzung entfernen <member>` | Take a member out of the cast | Manage Server |
| `story kanal` / `story kanal zeigen` | Show the story channel | Manage Server |
| `story kanal set <#channel>` | Set the story channel (the bot's permissions there are checked); changing it during a season re-posts the open round there and removes the old buttons | Manage Server |
| `story kanal aus` | Remove the story channel and pause a running season | Manage Server |
| `story start [runden] [ton]` | Draft the season plan ("bible") for review (slash only); 8 rounds by default, `ton` changes the tone for this season; warns if no verification role is set | Manage Server |
| `story bibel` / `story bibel zeigen` | Show the draft plan, privately (slash only) | Manage Server |
| `story bibel annehmen` | Accept the plan: picks the cast and announces the season in the channel | Manage Server |
| `story bibel neu` | Draft a new plan (slash only) | Manage Server |
| `story pause` | Pause the season | Manage Server |
| `story weiter` | Resume; checks the channel and re-posts a missing round | Manage Server |
| `story ende` | End the season early | Manage Server |
| `story neu` | Discard the chapter that is written but not yet posted; it is written again | Manage Server |
| `story zurueckziehen` | Take back a chapter that is already posted: its messages are deleted, its votes lapse, who joined or left the cast in that round is undone, the chapter is written again | Manage Server |
| `story streichen` | Remove option D from the open round (its votes lapse) | Manage Server |

**Schedule (Europe/Berlin).** At 12:00 the chapter is posted with options A–C. Until 16:00
members can propose an action with `story vorschlag`; at 16:00 one of the approved proposals
becomes option D. At 22:00 the vote closes and the result is posted, and the next chapter is
written overnight so it is ready at 12:00. A round is only posted between 12:00 and 18:00, so a
round never opens with less than four hours to vote, and never on the day the previous one
closed; otherwise it waits for the next day. A round posted after 16:00 has no option D. The
chapter after the last vote is the ending, without options.

**Voting.** One vote per person; the last click counts, so you can change your vote until the
round closes. The standings stay hidden until then, and the options do not show how risky they
are. A vote or a proposal needs the verification target role when one is set (see
[Verification](#verification)); without one, every member may take part. Everyone who votes
gets 20 bits once per round, paid through the [Economy](#economy) cog — none if economy is off
on the server. The first vote's reply says so, and also that voters can appear as a character
and how to opt out.

**Season.** A season has 8 rounds by default (3–10 with `story start`). A mod reviews the
season plan privately before it starts: `story start` drafts it, `story bibel neu` redraws it,
`story bibel annehmen` starts the season. Without a story channel no season can start.

**Members in the story.** Members appear as side characters without opting in; whoever doesn't
want to uses `/story optout`, at any time. The initial cast is 8 recently active members; members
who vote can join it as the rounds close, up to 12 (only current members who haven't opted out).
Someone who opted out of chat's memory (`/mynotes optout`) counts as opted out here too, until
they run `/story optin`. An opted-out or removed member leaves the story with the next chapter;
a chapter already written that still uses them is not posted but written again. An option that
names a member who has opted out or left since is shown without its text in what the bot posts
from then on (the votes for it still count).
For every cast member the Anthropic API receives the name, the notes chat keeps about them, some
of their recent messages from public channels the [chat](#chat) listening may read, and activity
numbers. Nothing of or about opted-out members is sent; while the bot can't tell who has opted
out, `story bibel annehmen` stops, no chapter is posted and `story besetzung` names nobody.

**Channel.** The story runs in one channel per server, set by a mod. The bot needs View Channel,
Send Messages, Embed Links and Read Message History there. If the channel is deleted or the bot loses
those permissions, the season pauses and the mods are told in the mod-log channel (the story
channel gets only a neutral line). Chapters are embeds with the options as fields and the
deadlines in the footer.

**Pauses.** A season pauses by itself after two rounds in a row without votes (the narrator
picks the winner of those rounds), after repeated API failures, or when a chapter is refused
twice by the code's checks (for example because it names someone who opted out); the reason
goes to the mods. `story weiter` resumes.

Powered by the best model (`claude-fable-5-2`) for chapters and the season plan and the fast
model (`claude-haiku-5-5`) for checking proposals; a season of 8 rounds costs about 3–4 USD. It
requires `ANTHROPIC_API_KEY`. Replies of this cog are in German, like the command names and the
story. The vote buttons survive restarts and `.cog reload story`; new slash commands need a full
restart to sync. Can be disabled per server with `.feature disable story`.

### Reminders

| Command | Does |
|---|---|
| `remindme <duration> <text>` | Set a reminder, e.g. `.remindme 2h walk the dog` (durations like timeouts: `10m`, `2h`, `1d`) — or a natural time, e.g. `.remindme morgen um 18 Uhr zocken` (see below) |
| `reminders` | List your pending reminders |
| `forget <id>` | Cancel a pending reminder by ID |

Delivery pings you in the channel the reminder was set in; if that fails (channel deleted, no
permission, …) it falls back to a DM. Only you are pinged: an `@everyone`, role or other member
mention in the reminder text shows up but notifies nobody. A reminder that comes due while the bot is offline still
fires — late by more than two minutes, it's delivered with an apology — checked on a 30-second
tick, so delivery can lag up to that long. Durations can't exceed 90 days and reminder text 500
characters; each member can have at most 10 pending reminders at once.

**Natural-language times.** If the first word isn't a duration and an `ANTHROPIC_API_KEY` is
configured, the whole phrase is handed to Claude (`claude-haiku-5-5`) to find the time, in German
or English: `.remindme morgen um 18 Uhr zocken`, `.remindme in zwei stunden pizza aus dem ofen`,
`.remindme next friday 9am call mum`, `.remindme 25.12. 10:00 Geschenke`. Times are read as
Europe/Berlin; a date without a time means 09:00, and a time that has already passed today means
tomorrow. The confirmation shows the absolute time so you can check the interpretation. Each
member gets 20 interpretations per 24 hours; plain durations (`10m`/`2h`/`1d`) are unlimited and
never touch the API. Without a key, or when the phrase can't be understood, you get the usual
"not a valid duration" reply. Note: on this path the text you typed is sent to the Anthropic API.

### Tickets

| Command | Does | Requires |
|---|---|---|
| `ticket open <text>` | Open a new ticket | — |
| `ticket reply <id> <text>` | Reply to a ticket | Manage Messages in the server, or the ticket's owner in a DM with the bot |
| `ticket close <id> [reason]` | Close a ticket | Manage Messages, or the ticket's owner |
| `ticket list` | List open tickets | Manage Messages |
| `ticket show <id>` | Show a ticket's transcript | Manage Messages |
| `ticket channel` / `ticket channel set #channel` / `ticket channel disable` | Show/set/disable the ticket channel | Manage Server |

A member opens a ticket and the conversation continues by DM: mod replies always reach the
user as an anonymous "Reply from the mod team" — no mod name, avatar, or mention. The ticket
channel, the palantir `tickets` category, and `logs/kurisu.log` still record which moderator
replied, so the audit trail survives even if palantir's log is muted. The palantir log channel
can be visible to more people than the ticket channel itself, so choose its visibility
deliberately if that distinction matters to you.

Mod subcommands (`reply`, `close`, `list`, `show`) run with the `.` prefix are only accepted
inside the configured ticket channel, since a prefix invocation leaves the command (and the
mod's name) visible in whatever channel it was typed in; the `/` version works anywhere and
always replies privately. The `channel …` config commands have no such restriction. Opening a
ticket is the same either way bar attachments: `/ticket open` keeps the request private but drops
any attached files, while `.ticket open` posts it (and its echo) in the channel it's run in.

Once a ticket is open, plain DMs to the bot are automatically forwarded into it — no command
needed. A member with open tickets on several servers instead uses
`.ticket reply <id> <text>` in the DM to pick which one. Attachments on both ticket messages
and DMs are downloaded and re-uploaded into the ticket channel (up to 8 MB) rather than stored
as links, since Discord's CDN URLs expire. The user must allow direct messages from server
members, or replies can't reach them — the bot warns about this when a ticket is opened.

Limits: one open ticket per member per server, 1500 characters per message, 200 messages per
ticket, and one DM every 5 seconds. Closed tickets are kept for 30 days, then deleted from
`tickets.json`. Like other cogs, tickets can be disabled per server with
`.feature disable tickets`.

A member-facing walkthrough of the same system — written to be pinned in a server rather than
read here — lives in [TICKETS.md](TICKETS.md).

### Export

`.export` / `/export` — Manage Server (bot owner bypasses the check) — scans every readable
channel and thread (active and archived, including forum posts) for the last 4 weeks of
messages, bots included, and DMs you a CSV with columns `timestamp, channel, author_id,
author, content, message_id, attachment_urls`. Only one export can run per server at a time;
`.export` again while one is running just reports that. The web dashboard offers a wider
choice, 1 to 12 weeks, when starting an export there.

The CSV is DM'd to you when the scan finishes. At 4+ weeks a plain CSV commonly outgrows a
DM's 10 MiB limit, so it's gzip-compressed first, and if it's still too big — or your DMs are
closed — you get pointed at the web dashboard instead, where a finished export stays
downloadable for 60 minutes. Over a window this wide that's the normal path, not a rare edge
case. Attachment URLs in the CSV expire after roughly 24 hours (Discord's CDN signing), so
save anything you need promptly. Can be disabled per server with `.feature disable export`.
A bot restart loses a running job — start it again.

A very large scan stops rather than exhausting the bot's memory: an export that would exceed
64 MiB or 150,000 messages aborts with an error telling you to retry with fewer weeks. The
whole CSV is built in RAM, so this is a real ceiling on a busy server, not a formality.

**This CSV contains raw message content** — handle the downloaded file the same way you'd
handle any export of your members' messages.

### Misc

Small standalone commands that don't fit any other feature; toggle with `.feature disable misc`.

| Command | Does |
|---|---|
| `avi [user]` (aliases `avatar`, `pfp`) | Posts a user's profile picture at full size (yours by default; server avatar if set) |

### Help

`.help` / `/help` lists the cogs you have any usable command in. `.help <cog>` /
`/help cog:<cog>` (case-insensitive) then lists that cog's commands you can use, with a one-line
description each. A slash command is named as it can be typed: a group shows the subcommand that
stands for it (`/story status`, not `/story`), and a command without a slash form shows only its
`.` name. A cog with many commands is listed over several messages. `/help`'s `cog` option
autocompletes to the cogs you can use.

### Management

Bot administration from Discord. Owner-only (bot owner account):

| Command | Does |
|---|---|
| `cog list/load/unload/reload <name>` | Manage cogs at runtime |
| `reloadall` | Reload every loaded cog |
| `sync` | Re-sync slash commands with Discord |
| `guilds` | List the servers the bot is in |
| `leave [guild_id]` | Leave a server (the current one when no ID is given) |
| `presence [text]` | Set the bot's status text, persisted across restarts (no text, or `clear`, clears it) |
| `shutdown` | Shut the bot down cleanly |

Server admins (`Manage Server`):

| Command | Does |
|---|---|
| `feature list/enable/disable <name>` | Soft-disable a cog's behavior in their own guild only |

The `name` option on `/cog load/unload/reload` and `/feature enable/disable` autocompletes,
scoped to what's actually actionable (e.g. `load` only suggests currently-unloaded cogs,
`feature enable` only suggests cogs currently disabled in that server).

By default, Discord hides the `/` versions of the owner-only commands from anyone but a
server Administrator, and the `feature` commands from anyone without `Manage Server` — as
with moderation, this is a UI default a server admin can override in Integrations, and doesn't
replace the bot-side check (only the actual bot owner can run the owner-only commands,
regardless of who can see them in the picker).

The bot loads each cog independently at startup — if one fails to load, the failure is
logged and the rest of the bot still starts. Extensions unloaded via `.cog unload` stay
unloaded across restarts, and `management` itself can't be unloaded.

### Web API

An HTTP/JSON API (`cogs/webapi.py`), read-only except `POST .../export` and the memory
endpoints (notes, switches, listening, tidying up), for a separate web
frontend — mirrors the `stats` cog's queries as JSON instead of Discord embeds, plus
name/avatar resolution from the bot's live cache. Infra: it appears in `.feature`, but toggling
it there has no effect. Full request/response reference in [API.md](API.md).

Requires `WEBAPI_KEY` in `.env` (comma-separated to accept multiple keys during rotation) — every
request needs a matching `X-API-Key` header, or the server doesn't start at all. Binds to
`WEBAPI_HOST`/`WEBAPI_PORT` (default `127.0.0.1:8080`); not exposed publicly by the bot itself — a
frontend on the same host calls it over localhost.

| Endpoint | Returns |
|---|---|
| `GET /api/meta` | Bot owner id, guild count |
| `GET /api/health` | Uptime, gateway latency, per-cog load state, data-file sizes — bot-wide, owner-tier |
| `GET /api/guilds` | Tracked guilds (id/name/icon) |
| `GET /api/guilds/{id}/overview` | Server totals, trend |
| `GET /api/guilds/{id}/top` \| `/channels` \| `/voice` | Ranked lists (`period=week/month/year/all`, optional `limit=N`) |
| `GET /api/guilds/{id}/activity` | Hour×weekday grid |
| `GET /api/guilds/{id}/growth` | Joins/leaves/net |
| `GET /api/guilds/{id}/members/{uid}` | One member's profile |
| `GET /api/guilds/{id}/quietest` | Least-active members, last 30 days (optional `limit=N`) |
| `GET /api/guilds/{id}/leveling` | XP leaderboard from `xp.json` (optional `limit=N`) |
| `GET /api/guilds/{id}/economy` | Bits leaderboard from `economy.json`, including payday streak (optional `limit=N`) |
| `GET /api/guilds/{id}/warnings` | Moderation warnings from `warnings.json`, spicy/mod-tier (optional `limit=N`) |
| `GET /api/guilds/{id}/security` | Cerberus mode/config + live lockdown status, spicy/mod-tier |
| `GET /api/guilds/{id}/palantir` | Palantir logging config + cached-message count (config only, spicy/mod-tier — surveillance content never exposed) |
| `GET /api/guilds/{id}/verification` | Verification role/welcome-channel config, spicy/mod-tier |
| `GET /api/guilds/{id}/moderation` | Mod-log channel + currently-locked channels, spicy/mod-tier (restoration snapshots never exposed) |
| `GET /api/guilds/{id}/features` | Per-guild `.feature` cog toggle state, spicy/mod-tier |
| `GET /api/guilds/{id}/channels/{cid}` | One channel: totals, share, trend, daily/weekly series, top posters (`limit`, default 10), weekday split |
| `GET /api/guilds/{id}/members/{uid}/series` | One member's messages and voice time per day/week (`period`, default `year`) |
| `GET /api/users/{uid}/reminders` | A user's own pending reminders — not guild-scoped |
| `POST /api/guilds/{id}/export` | Start an export job for this guild (mod-only, live-checked) |
| `GET /api/guilds/{id}/export` | Current/last export job status for this guild |
| `GET /api/guilds/{id}/export/download` | Download the finished export's CSV |
| `GET` / `PUT /api/guilds/{id}/memory` | Kurisu's notes, the memory and listening switches, the channels she may listen in and the members who opted out with their names / flip a switch — manager-tier |
| `POST` / `DELETE /api/guilds/{id}/memory/notes`, `PATCH` / `DELETE .../notes/{nid}` | Add a note, delete a member's or all notes, edit or delete one — manager-tier |
| `PUT /api/guilds/{id}/memory/channels/{cid}` | Exclude a channel from listening, or include it again — manager-tier |
| `PUT /api/guilds/{id}/memory/optout/{uid}/names` | Replace the names mods keep for a member who opted out (no note may name them; `GET .../memory` lists every opted-out member with all their names as `optout`), manager-tier |
| `POST` / `GET /api/guilds/{id}/memory/listen` | Start a listening run now / whether one is running and how the last one went — manager-tier |
| `GET /api/guilds/{id}/memory/listen/report` | Listening runs, notes kept and estimated cost over the last `days` (1–30) — manager-tier |
| `GET` / `POST /api/guilds/{id}/memory/tidy`, `POST .../memory/tidy/{key}` | Suggestions for tidying up the notes and how the last review went / start a review / apply or dismiss one suggestion, manager-tier |
| `GET /api/guilds/{id}/llm-usage` | Tokens and estimated cost of the Claude-backed features per day, feature and model (`period`) — manager-tier |
| `GET /api/llm-usage` | The same across all servers, with a per-server breakdown — bot owner only |
| `GET` / `POST /api/evals` | The prompt checks (see [Tests](#tests)): cases, whether a run is going on, the last result / start a run (`runs` 1 to 5, optional `kinds`; one at a time, 10 minutes apart, costs money), bot-wide, owner-tier |

Member profiles (`/members/{uid}`) also include the member's economy payday streak alongside
balance/rank.

A third sensitivity tier, `self`, exists alongside harmless/spicy: `self`-tier data (currently
just reminders) is scoped to one specific user, not readable by other members or by mods —
`{uid}` must come from the calling consumer's own authenticated session, never user input. A
fourth tier, `owner`, covers bot-wide runtime state (currently `/api/health` and `/api/evals`): not
guild-scoped, and only for the bot owner. Like `self`, it is enforced by the consumer, not the
bot. The `manager` tier (memory and usage) is the one the bot enforces itself: every call
carries the acting user's id as `requested_by`, and the bot checks live that this user is the
bot owner or has Manage Server in the guild. Full tier semantics are in [API.md](API.md).

### Logging & data files

In addition to the console, everything is written to a rotating logfile at `logs/kurisu.log`
(5 MB per file, 3 backups kept), so errors can be reviewed without needing to capture the
terminal output. This covers uncaught errors from commands and events too, since discord.py
routes those through the same logging system.

All data files live in the project root and are created automatically on first use — no
manual setup needed:

| File | Holds |
|---|---|
| `warnings.json`, `channel_locks.json`, `mod_log.json` | Warnings, pre-lock permission snapshots, mod-log channel |
| `xp.json`, `messages.json`, `leveling_exclude.json` | XP, monthly message counts, XP-excluded targets |
| `economy.json` | Bits balances |
| `verification.json` | Verification role configuration |
| `cerberus.json` | Cerberus config, including active lockdown state |
| `palantir.json`, `palantir_messages.json` | Palantir config, message cache |
| `management.json` | Unloaded extensions, per-guild feature toggles |
| `chat_memory.json` | Kurisu's chat notes about each server and its members (with when a mod last edited one, `edited`, and which mod last entered, edited or approved its text and when, `mod`, kept when she replaces it), the memory and listening settings (excluded channels, opt-outs, and per opted-out member the names they gave, the names a mod added and earlier names the bot saw on them, `optout_names`), a log of her listening runs (numbers only, the last 200 per server), whether a failed automatic run is being retried (`listen_retry`), the last review of her notes with its suggestions (`tidy`) and the suggestions a mod dismissed (`tidy_dismissed`, the last 200) |
| `llm_usage.json` | Rate-limit state of the Claude-backed features (summary, explain, reminders, wrapped, catchup, chat) |
| `llm_stats.json` | Daily token totals of the Claude-backed features per server, feature and model, kept 400 days; numbers only, shown as estimated cost in the web dashboard |
| `prompt_evals.json` | The last result of the prompt checks run from the web dashboard (pass counts, failure reasons with the model's answers to the invented cases, tokens, cost), and when the last run ended (for the cooldown) |
| `reminders.json` | Pending reminders |
| `tickets.json` | Ticket channel per server, open/closed tickets with transcripts |
| `story.json` | Per server the story state: channel, the current season (plan, cast, chapters, who voted what until the season ends, then only the counts and who took part), and the members who opted out; the last season stays until the next one starts; gitignored |
| `stats.db` | Server statistics (SQLite — the one non-JSON data file) |

Palantir additionally stores archived attachment bytes under `palantir_attachments/` when
archiving is turned on.

## Setup Instructions

1. **Get a Discord Bot Token:**
   - Go to the [Discord Developer Portal](https://discord.com/developers/applications).
   - Create a New Application and navigate to the **Bot** tab.
   - Click **Add Bot** and then **Reset Token** to copy your bot's token.
   - Under **Privileged Gateway Intents**, make sure to enable the **Message Content Intent**
     (required for the bot to read messages) and the **Server Members Intent** (required for
     cerberus's high-value-role detection and palantir's member logging).

2. **Configure your Token:**
   - Copy `.env.example` to `.env`:
     ```bash
     cp .env.example .env
     ```
   - Open `.env` and replace `DISCORD_TOKEN`'s `your_bot_token_here` with your actual Discord
     Bot Token.
   - Optionally, set `SIGHTENGINE_API_USER` / `SIGHTENGINE_API_SECRET` (free account at
     [sightengine.com](https://sightengine.com)) to enable the [AI Detect](#ai-detect) `.aicheck`
     command; leave them blank to skip it.
   - Optionally, set `TRACE_MOE_API_KEY` to raise the rate limit for [Trace Anime](#trace-anime)'s
     `.trace` command; it works anonymously without one.
   - Optionally, set `ANTHROPIC_API_KEY` to enable [Summary](#summary)'s `.summary` / `/summary`,
     [Catchup](#catchup) and the other Claude-backed features; leave it blank to skip them.
   - Optionally, set `STATS_DB_PATH` to keep `stats.db` somewhere other than next to the code.
   - Optionally, set `WEBAPI_KEY` (plus `WEBAPI_HOST`/`WEBAPI_PORT` if not using the defaults) to
     enable the [Web API](#web-api) cog for a separate web frontend; leave `WEBAPI_KEY` blank to
     skip it.
   - Optionally, set `EXPORT_WEB_URL` to that frontend's base URL, so [Export](#export)'s
     too-large-for-DM hint links straight to the download page instead of just naming it.

3. **Invite the Bot to your Server:**
   - In the Developer Portal, go to **OAuth2** -> **URL Generator**.
   - Under **Scopes**, select `bot` and `applications.commands` (the latter is required for
     the `/` slash commands to register).
   - Under **Bot Permissions**, select:
     - `Read Messages/View Channels`
     - `Send Messages`
     - `Embed Links`, `Attach Files` (most replies are embeds; captions/trace/palantir
       upload files)
     - `Read Message History`
     - `Kick Members`, `Ban Members`, `Moderate Members`, `Manage Messages`, `Manage Channels`,
       `Manage Roles` (needed for the moderation commands, `lock`/`unlock`, verification's
       role grants, and cerberus's lockdown mechanism)
     - `Manage Server` (needed for palantir to name the invite a member joined through)
     - `View Audit Log` (needed for palantir to attribute ban/kick/timeout/role-grant actions
       to the responsible moderator by name)
   - Copy the generated URL and open it in your browser to invite the bot to your server.

4. **Run the Bot:**
   - Requires **Python 3.10+**.
   - Set up and activate the virtual environment:
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     pip install -r requirements.txt
     ```
   - Run the bot script:
     ```bash
     python bot.py
     ```
   - Or use the bundled `./runbot.sh`, which does the venv setup, dependency install, and
     launch in one step — on a first run with no `.env` it creates one and exits, so fill in
     your token and run it again.

## Tests

`tests/` holds offline checks for the chat cog (answers, notes, listening, tidying up), the
prompt checks (with canned answers, see below), the usage statistics, `/summary`, the name
triggers, the web API and the story game: `check_story.py` (the rules), `check_story_model.py`
(the requests to the model and the material about the cast) and `check_story_discord.py` (timer,
buttons and commands). They never start the bot: Discord
objects and Claude's answers are fakes, and the data files are redirected to a temp folder.

```bash
.venv/bin/python tests/run.py            # all checks, about a minute
.venv/bin/python tests/run.py listen     # only those whose file name contains "listen"
```

A check passes if it exits 0 and prints no `FAIL` line. They cover the rules in the code
(what is sent, who a note belongs to, limits, permissions), not how good an answer or a note is.
They run on every push and pull request through GitHub Actions (`.github/workflows/tests.yml`,
Python 3.13 with `requirements.txt` installed).

### Prompt checks

What the offline checks can't say, whether Claude behaves as intended with Kurisu's real
prompts, the prompt checks ("evals") do: `evals/cases.json` holds about 30 invented cases
(fictional members and chat, never real data) for the four memory prompts: a note at the end of
an answer (`reply`), notes from overheard chat (`listen`), a review of the notes (`tidy`) and
the check whether a note names a member who opted out (`names`). `evals/runner.py` sends each
case the way the live feature builds its request (same prompts, model, effort, token limit and
answer schema) and judges the answer with the live code that decides what is stored, e.g. "a
note about the writer mentioning cello", "no note", "notes 1 and 2 merged, nothing deleted",
"blocked"; where that code would drop a wrong note anyway (a name two members share, a member
who opted out, a duplicate), also on what the model proposed. Each case runs 3 times; a case
passes when every run does. They need the API key and
**cost real money** (up to about a hundred requests per full run, most of them on the priciest
model), so they never run in `tests/run.py` or in CI; they are started by hand:

```bash
.venv/bin/python scripts/prompt_eval.py --list               # the cases, nothing sent
.venv/bin/python scripts/prompt_eval.py --dry                # build every request, nothing sent, no key needed
.venv/bin/python scripts/prompt_eval.py                      # all cases, 3 runs each; asks before sending
.venv/bin/python scripts/prompt_eval.py --kind names --runs 1 --yes
.venv/bin/python scripts/prompt_eval.py --case tidy-contradiction
```

It prints one line per case (`3/3 ok`, `1/3 FAILED` with the reasons and the model's answer)
and a summary with tokens and the estimated cost, and exits with 1 when a case failed; stopped
with Ctrl-C, it still prints what the requests sent so far cost. It is safe next to the running
bot: it doesn't start the bot, takes the key as `bot.py` does (a line in `.env` wins over an
exported `ANTHROPIC_API_KEY`) and says which of the two it used, and writes no data file (its usage statistics go to a temporary folder, since the bot rewrites
`llm_stats.json` from memory, so its requests are not on the usage page). The owner can also
start a run from kurisu-web's Health page (`POST /api/evals`); those requests appear in the
usage statistics under "global" as `Evals/reply`, `Evals/listen`, `Evals/tidy` and
`Evals/names`, and the last result is kept in `prompt_evals.json`.

### Story dry run

`scripts/story_dryrun.py` plays a whole [Story](#story) season against the real model with an
invented cast and random votes, and writes all chapters to a file, to judge drift, the arc and the
German prose before a first real season. It uses no notes, messages or statistics of real members
and no proposals. Like the prompt checks it **costs real money** (about 3–4 USD for a full
season), asks before sending, and keeps its usage statistics in a temporary folder:

```bash
.venv/bin/python scripts/story_dryrun.py [--rounds N] [--seed S] [--tone TEXT] [--out FILE]
```

## Running as a Background Service (systemd)

Running `python bot.py` or `./runbot.sh` directly ties the bot to your terminal session —
it stops the moment you disconnect. To keep it running on a server after an SSH disconnect
(and restart it automatically on crash or reboot), use the bundled `kurisu.service` template:

1. **Copy the unit file and fill in the placeholders:**
   ```bash
   sudo cp kurisu.service /etc/systemd/system/kurisu.service
   sudo nano /etc/systemd/system/kurisu.service
   ```
   Replace `youruser` with the user the bot should run as, and both `/path/to/Kurisu`
   placeholders with the absolute path to this repo (e.g. `/home/youruser/Kurisu`).

2. **Enable and start it:**
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now kurisu
   ```
   `enable --now` starts the bot immediately and again on every future boot. Create `.env`
   first: without it `runbot.sh` exits at once and systemd retries every 5 seconds.

3. **Check status and logs:**
   ```bash
   sudo systemctl status kurisu
   journalctl -u kurisu -f
   ```

4. **Manual control:**
   ```bash
   sudo systemctl restart kurisu
   sudo systemctl stop kurisu
   ```
   `.shutdown` (owner-only, see [Management](#management)) exits the bot cleanly, so systemd
   won't auto-restart it — only a crash triggers the automatic restart.
