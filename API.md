# Kurisu Web API Specification

Reference for applications consuming the bot's HTTP/JSON API (the `webapi` cog, `cogs/webapi.py`) — read-only except for `POST /api/guilds/{gid}/export`, which starts an on-demand message-export job, and the `/api/guilds/{gid}/memory` endpoints, which manage Kurisu's chat notes, her memory and listening switches, and the channels she listens in, start a listening run, and tidy up her notes. The canonical consumer is the [kurisu-web](https://github.com/Bakasilisk/kurisu-web) dashboard, but any server-side application holding an API key can use it.

## Overview

- **Protocol:** HTTP/1.1, JSON responses (`application/json`), except the CSV download at `GET /api/guilds/{gid}/export/download` which responds `text/csv`. Every endpoint is `GET` except the mutating ones: `POST /api/guilds/{gid}/export`, which starts a background export job, and the memory management under `/api/guilds/{gid}/memory` (`PUT` on `/memory`, `/memory/channels/{cid}` and `/memory/optout/{uid}/names`, `POST` on `/memory/notes`, `/memory/listen`, `/memory/tidy` and `/memory/tidy/{key}`, `PATCH`, `DELETE`).
- **Bind address:** `WEBAPI_HOST`:`WEBAPI_PORT` (defaults `127.0.0.1:8080`). The server binds localhost by default; public exposure is expected to happen via a TLS-terminating reverse proxy (e.g. an `api.` nginx server block).
- **Availability:** if the `WEBAPI_KEY` environment variable is unset, the server does not start at all. If the bot is running but has recorded no stats yet (`stats.db` missing), endpoints still respond — statistics simply come back as zeros / `null` / empty lists.

### Security model

This is a **trusted server-to-server API with no per-user authorization**. A valid key grants access to every guild the bot is in and every member's statistics. Consumers (like kurisu-web) must enforce their own user-facing scoping (e.g. "admins only see their own guilds") *before* calling this API. Never expose the API or its key directly to browsers.

### Sensitivity tiers

Every endpoint carries a documented sensitivity tier, `harmless`, `spicy`, `self`, or `owner`, to support a **future** per-user access layer: any member would be able to read `harmless` data (their own and others' chat activity and gamification stats), `spicy` data (moderation actions, security posture, surveillance state, server setup/config) stays mod-only, `self` data is visible only to the specific user it belongs to, and `owner` data is visible only to the bot owner.

`self`-tier data isn't member-readable (not `harmless` — it's not meant for anyone-about-anyone) and isn't mod-readable (not `spicy` — a mod has no special claim to another user's personal data). A consumer must derive `{uid}` exclusively from its own authenticated session (exactly as kurisu-web's `/me` flow does today), **never** from user-supplied input — there is no guild-membership or moderator check that could substitute for that, since these endpoints aren't guild-scoped at all.

`owner`-tier data is bot-wide runtime state (currently `/health` and the prompt checks, `/evals`): it isn't about any guild, so neither a guild's admins nor its members have a claim to it. Like `self`, it isn't guild-scoped, and the consumer gates it — kurisu-web shows it only to a session whose user matched `/meta`'s `owner_id` at login.

**Today, this tier is documentation and response-shape structure only** — it is *not yet enforced* by the API itself. Enforcement currently happens frontend-side (kurisu-web's own guild-scoping, for `self` its own-session `{uid}` derivation, and for `owner` its session owner check) or is expected to happen server-to-server (a trusted consumer decides who sees what); `cogs/webapi.py` does not itself check a per-user role before answering a request. Treat the tier as a contract for how a future auth layer will gate these endpoints, and as a hard rule for this cog's own design: **a spicy field must never be nested inside a harmless endpoint's response** — e.g. warnings are deliberately not part of `/members/{uid}`, they live solely on the spicy `/warnings` endpoint, so that a future harmless-only auth scope can safely expose `/members/{uid}` wholesale without a field-level allowlist. The same isolation applies to `self` and `owner`: a field of either tier must never be nested inside a response of another tier.

| Endpoint | Tier |
|---|---|
| `/meta`, `/guilds`, `/overview`, `/growth`, `/top`, `/channels`, `/channels/{cid}`, `/voice`, `/leveling`, `/economy`, `/members/{uid}`, `/members/{uid}/series` | harmless |
| `/activity`, `/quietest`, `/warnings`, `/security`, `/palantir`, `/verification`, `/moderation`, `/features`, `/export`, `/export/download` | spicy |
| `/users/{uid}/reminders` | self |
| `/memory`, `/memory/channels/{cid}`, `/memory/optout/{uid}/names`, `/memory/listen`, `/memory/listen/report`, `/memory/tidy`, `/memory/tidy/{key}`, `/memory/notes`, `/memory/notes/{nid}`, `/guilds/{gid}/llm-usage` | manager |
| `/health`, `/llm-usage`, `/evals` | owner |

**`manager` is the one tier the API enforces itself.** These endpoints (and the two export endpoints that take `requested_by`) require the acting user's id and check it live against Discord on every request: the bot owner, or a current member of the guild with Manage Server. A consumer must take that id from its own authenticated session, never from user input. `/llm-usage` (all guilds) is checked the same way against the bot owner alone.

Note: `/activity` is tiered **spicy** here by deliberate API-side operator choice, even though the bot's own `.stats activity` command is open to every member in the Discord UI. The two don't have to match — the API's tiering is a separate, intentionally more conservative decision (fine-grained hour×weekday activity patterns are treated as more sensitive in aggregate/API form than a one-off Discord command reply).

### Data sources / cog coverage

Which cogs' data is surfaced through this API, and which are deliberately left out:

| Cog | Surfaced | Notes |
|---|---|---|
| stats | yes (existing) | `overview`/`top`/`channels`/`channels/{cid}`/`activity`/`voice`/`growth`/`members/{uid}`/`members/{uid}/series`/`quietest` |
| leveling | yes | `/leveling` + member enrichment |
| economy | yes | `/economy` + member enrichment |
| moderation | yes (spicy) | `/warnings` (warnings) + `/moderation` (mod-log channel + locked-channel list; restoration snapshots never exposed) |
| cerberus | yes (spicy) | `/security` |
| palantir | config only (spicy) | `/palantir` — **surveillance cache/content never exposed** |
| verification | config only (spicy) | `/verification` |
| export | yes (spicy) | `POST`/`GET /export` (job start/status) + `GET /export/download` (CSV) — on-demand message export (4 weeks by default, 1–12 selectable via the `weeks` body field), the one endpoint family that returns message content; sourced live from Discord via `channel.history`, never from palantir's cache |
| reminders | yes (self) | `/users/{uid}/reminders` — a user's own pending reminders only |
| anilist, triggers, captions, aidetect, trace | no | stateless — nothing persisted |
| chat | notes (manager) | `/memory` + `/memory/notes` + `/memory/tidy` — Kurisu's notes about the server and its members, read and write, through the live Chat cog; conversations are in memory only and never exposed |
| llm (helper) | yes (manager / owner) | `/guilds/{gid}/llm-usage`, `/llm-usage` — daily token totals per feature and model from `llm_stats.json` with an estimated cost; no content, no user ids |
| summary, explain | no | rate-limit state (`llm_usage.json`) is persisted, visible through `/health` as file size/mtime only; both appear in `/features` |
| management | config only (spicy) | `/features` — per-guild `.feature` toggle state, one entry per toggleable cog; global disable state also surfaced |
| help, webapi | no | infra cogs — nothing persisted worth surfacing |
| bot / runtime | yes (owner) | `/health` — uptime, gateway latency, per-cog load state, data-file sizes; never file contents |
| prompt checks (`evals/`) | yes (owner) | `GET`/`POST /evals`: runs Kurisu's memory prompts against Claude with invented cases (`evals/cases.json`) and reports which behaved as intended; the last result is kept in `prompt_evals.json` |

### Authentication

Every request — including `/api/meta` — must carry the key in a header:

```
X-API-Key: <key>
```

The server accepts any key from the comma-separated `WEBAPI_KEY` set (multiple keys allow zero-downtime rotation and multiple consumers). Comparison is constant-time. A missing or wrong key yields:

```
401 {"error": "unauthorized"}
```

### Errors

Errors are JSON objects with a single `error` string:

| Status | Body | Meaning |
|---|---|---|
| `400` | `{"error": "invalid guild id"}` | `{gid}` is not an integer |
| `400` | `{"error": "invalid user id"}` | `{uid}` is not an integer |
| `400` | `{"error": "invalid channel id"}` | `{cid}` is not an integer |
| `401` | `{"error": "unauthorized"}` | missing/invalid `X-API-Key` |
| `404` | `{"error": "unknown guild"}` | the bot is not in guild `{gid}` (or it isn't cached) |
| `404` | `{"error": "unknown channel"}` | `/channels/{cid}`: the channel is neither in the guild's cache nor in this guild's recorded stats |
| `404` | `{"error": "unknown channel"}` | `/memory/channels/{cid}`: the channel is neither one she could listen in nor an excluded one |
| `404` | `{"error": "unknown member"}` | `/memory/optout/{uid}/names`: that user has not opted out in this guild |
| `400` | `{"error": "invalid names"}` | `/memory/optout/{uid}/names`: `names` isn't a list, has more than 10 entries, or an entry isn't text of 3 to 32 characters once cleaned or holds 15 or more digits in a row (a mention or a user id) |
| `400` | `{"error": "invalid json"}` | export start: the POST body isn't valid JSON; memory `POST`/`PUT`/`PATCH`: the body isn't valid JSON or isn't a JSON object |
| `400` | `{"error": "invalid requested_by"}` | export start/download, memory, llm-usage: `requested_by` (JSON body on `POST`/`PUT`/`PATCH`, query string on `GET`/`DELETE`) is missing or isn't an integer |
| `403` | `{"error": "not permitted"}` | same endpoints: `requested_by` is neither the bot owner nor a current member with Manage Server in this guild (`/llm-usage`: not the bot owner) |
| `403` | `{"error": "export disabled"}` | export is disabled for this guild via `.feature disable export` |
| `409` | `{"error": "already running", "job": {…}}` | export start: a job is already running for this guild |
| `409` | `{"error": "disabled"}` | `POST /memory/listen`: chat is disabled for this guild, the bot has no API key, or memory is off |
| `409` | `{"error": "off"}` | `POST /memory/listen`: listening is switched off for this guild |
| `409` | `{"error": "busy"}` | `POST /memory/listen`: a listening run (automatic or manual) is going on in this guild |
| `409` | `{"error": "early", "retry_after": <int>}` | `POST /memory/listen`: the last run was less than 15 minutes ago; `POST /memory/tidy`: the last review was less than an hour ago (5 minutes after a failed one); `retry_after` is in seconds |
| `409` | `{"error": "busy"}` / `{"error": "empty"}` / `{"error": "unavailable"}` | `POST /memory/tidy`: a review is going on / the guild has no notes / the bot has no API key |
| `409` | `{"error": "stale"}` | `POST /memory/tidy/{key}` with `apply`: a note the suggestion names changed or is gone since |
| `400` | `{"error": "bad action"}` | `POST /memory/tidy/{key}`: `action` is neither `apply` nor `dismiss` |
| `404` | `{"error": "unknown suggestion"}` | `POST /memory/tidy/{key}`: the key is no current suggestion |
| `500` | `{"error": "internal error"}` | unhandled server error (details in the bot log) |
| `503` | `{"error": "export unavailable"}` | the `export` cog isn't loaded |
| `503` | `{"error": "chat unavailable"}` | memory endpoints: the `chat` cog isn't loaded (`/memory/listen`, `/memory/channels/{cid}`, `/memory/tidy`, `/memory/optout/{uid}/names`: or predates the endpoint) |
| `503` | `{"error": "llm unavailable"}` | llm-usage: the LLM helper can't be imported (Anthropic SDK missing) |
| `400` | `{"error": "invalid runs"}` / `{"error": "invalid kinds"}` / `{"error": "no cases"}` | `POST /evals`: `runs` isn't an integer from 1 to 5 / `kinds` isn't a non-empty list of `reply`, `listen`, `tidy`, `names` / no case has those kinds |
| `409` | `{"error": "busy"}` / `{"error": "unavailable"}` / `{"error": "early", "retry_after": <int>}` | `POST /evals`: a run is going on / the bot has no API key / the last run finished less than 10 minutes ago (`retry_after` in seconds) |
| `503` | `{"error": "evals unavailable"}` | `/evals`: the runner or the LLM helper can't be imported, or `evals/cases.json` can't be read or fails validation |

Note: requesting stats for a **user** the bot doesn't know is *not* an error — see `/members/{uid}` below.

Note: the `/users/{uid}/...` endpoints (currently just `/users/{uid}/reminders`) aren't guild-scoped, so the `404 unknown guild` row never applies to them — an unknown `{uid}` on those endpoints isn't an error either (see `/users/{uid}/reminders` below), only a malformed `{uid}` is.

## Conventions

- **Snowflake IDs are strings.** Discord IDs exceed 2^53 and would be corrupted by JSON consumers using IEEE-754 doubles (i.e. JavaScript). Path parameters (`{gid}`, `{uid}`) are the decimal snowflake.
- **Days and hours are UTC.** Dates appear as `"YYYY-MM-DD"` strings; hours are integers `0–23` in UTC.
- **`period` query parameter.** Endpoints that accept it take one of `week` (last 7 days), `month` (last 30 days), `year` (last 365 days), or `all`, matched case-insensitively (`?period=WEEK` is honored as `week`). The window is computed at day granularity: `day >= today_utc − N days`. An unrecognized value silently falls back to the endpoint's default (no error). The response echoes the period actually used, always lowercase.
- **`limit` query parameter.** The ranked-list endpoints (`/top`, `/channels`, `/voice`, `/quietest`, `/leveling`, `/economy`, `/warnings`) accept an optional `limit` — a positive integer capping the number of `entries` returned (applied after sorting, so it's always the top/bottom N). When absent, non-numeric, or `<= 0`, the full list is returned (no error), which can be as long as the guild's member/channel count — pass a `limit` unless you really need everything. The one exception is `/channels/{cid}`, whose `limit` caps its `top` posters list and falls back to **10**, not the full list. There is no offset/pagination. `/moderation`, `/features`, and `/users/{uid}/reminders` take no `limit` param at all — each returns an inherently bounded list (locked channels, toggleable cogs, a per-user reminder cap), not a leaderboard.
- **Series bucketing.** The two time-series endpoints (`/channels/{cid}`, `/members/{uid}/series`) bucket by day for `week`/`month` and by week for `year`/`all`, echoed as `"bucket": "day"` or `"week"`. A week bucket's key is the `"YYYY-MM-DD"` of that week's Monday (UTC). `series` holds only buckets that have data, sorted ascending; the consumer fills gaps with zeros. `start` is the first bucket of the window: the period start for day buckets, the Monday on or before the period start for week buckets, and `null` for `all` (fill from the first bucket present). The first week bucket of a `year` window can be partial, since the window itself still starts at `today_utc − 365 days`.
- **No rate limiting.** Be a considerate consumer; every request runs SQL against the bot's stats database.
- **`weeks` request-body parameter (export start only).** Unlike `period`/`limit` above (query parameters on `GET` endpoints), `POST /api/guilds/{gid}/export` accepts an optional `weeks` field in its JSON **body**: an integer 1–12. Missing, non-numeric, or out-of-range values silently fall back/clamp (4 as the default, 12 as the ceiling) rather than 400ing — the same silent-fallback idiom as `period`/`limit`, just on a body field instead of a query string. The effective value actually used comes back as `"weeks"` on the job object, so the caller always knows the real window even after a clamp.

### Shared objects

**User** — resolved from the bot's live member cache:

```json
{"id": "123456789012345678", "name": "Display Name", "avatar": "https://cdn.discordapp.com/..."}
```

If the user isn't in the cache (left the guild, or the cache is cold), `name` is `"Unknown"` and `avatar` is `null`. `name` is the guild display name (nickname if set).

**Channel:**

```json
{"id": "123456789012345678", "name": "general"}
```

If unresolvable, `name` is `"unknown-channel"`. The name has no leading `#`.

**Guild:**

```json
{"id": "123456789012345678", "name": "My Server", "icon": "https://cdn.discordapp.com/..."}
```

`icon` is `null` if the guild has no icon.

---

## Endpoints

### GET `/api/meta`

Bot-level metadata, intended for the consumer's "is this user the bot owner?" check.

```json
{"owner_id": "123456789012345678", "guild_count": 3}
```

- `owner_id` — string snowflake of the bot application's owner, or `null` if it can't be resolved.
- `guild_count` — number of guilds the bot is currently in.

### GET `/api/health`

**Tier:** owner

Bot runtime state: uptime, gateway latency, which cogs loaded, and the size of the data files. Not guild-scoped (no `{gid}`), takes no query parameters.

```json
{
  "started_at": "2026-10-10T08:00:00+00:00",
  "uptime_seconds": 12345,
  "latency_ms": 42.1,
  "guild_count": 3,
  "member_count": 1500,
  "versions": {"python": "3.13.5", "discordpy": "2.7.1"},
  "cogs": [
    {"name": "aidetect", "state": "failed", "error": "ExtensionFailed: …"},
    {"name": "stats", "state": "loaded", "error": null},
    {"name": "trace", "state": "disabled", "error": null},
    …
  ],
  "data_files": [{"name": "stats.db", "bytes": 1048576, "modified": "2026-10-10T07:59:00+00:00"}, …]
}
```

- `started_at` — ISO8601 UTC, when `bot.py`'s `main()` began loading extensions. `uptime_seconds` — integer seconds since then. Both are `null` when the running process predates this field (it is set by `bot.py`, so it needs a full bot restart, not a `.cog reload webapi`).
- `latency_ms` — gateway heartbeat latency in milliseconds, one decimal; `null` before the first heartbeat or while disconnected.
- `guild_count` — as in `/meta`. `member_count` — sum of each guild's member count (a guild whose count Discord hasn't sent counts as 0).
- `cogs` — one entry per `cogs/*.py` except `__init__.py` and the helper modules `storage.py`/`llm.py`, sorted by name. `state` is checked in this order: `disabled` (in `management.json`'s global `disabled_extensions`), `loaded`, `failed` (raised during `bot.py`'s startup load; `error` is `"<ExceptionType>: <message>"`), else `unloaded`. `error` is `null` unless `state` is `failed`. A cog that failed at startup and was later loaded by hand shows `loaded`. Load failures from `.cog load` after startup are not recorded, so such a cog shows `unloaded`.
- `data_files` — `stats.db` (at `STATS_DB_PATH`), its `-wal` file, and the JSON data files the bot writes in the repo root (`warnings.json`, `xp.json`, `economy.json`, `palantir_messages.json`, …); files that don't exist are omitted. `modified` is the file's mtime, ISO8601 UTC. Only `os.stat` is used: **file contents are never read or returned** (`palantir_messages.json` is palantir's message cache, see `/palantir`).

### GET `/api/guilds`

All guilds the bot is in, as an array of Guild objects:

```json
[{"id": "…", "name": "…", "icon": null}, …]
```

### GET `/api/guilds/{gid}/overview`

All-time and recent-trend summary for one guild.

```json
{
  "guild": {"id": "…", "name": "…", "icon": "…"},
  "total_messages": 41230,
  "total_words": 310022,
  "first_day": "2025-11-02",
  "active_members_30d": 41,
  "avg_day": 162.3,
  "reactions": 5120,
  "voice_seconds": 884211,
  "trend": {"recent": 4801, "prior": 4302, "pct": 11.6, "text": "up 11.6% vs prior 30d"}
}
```

- `total_messages` / `total_words` — all-time totals across all tracked channels.
- `first_day` — earliest day with recorded data, or `null` if the guild has no data.
- `active_members_30d` — distinct users who sent at least one message in the last 30 days.
- `avg_day` — float: `total_messages / days elapsed since first_day` (inclusive; at least 1 day).
- `reactions` — all-time reactions given by members.
- `voice_seconds` — all-time voice-channel time, summed over members, in seconds.
- `trend` — last 30 days (`recent`) vs the 30 days before that (`prior`). `pct` is a float percentage change, or `null` when `prior` is 0 (no baseline). `text` is a human-readable summary of the same numbers.

For a poster leaderboard, use `/top` — earlier versions of this endpoint included a `top_posters` list; it has been removed.

### GET `/api/guilds/{gid}/top`

Message-count leaderboard.

Query: `period` (default `all`), `limit`.

```json
{"period": "all", "entries": [{"user": {…}, "count": 9241}, …]}
```

`entries` is sorted by `count` descending and covers every user with at least one message in the window (up to `limit`).

### GET `/api/guilds/{gid}/channels`

Per-channel message counts.

Query: `period` (default `all`), `limit`.

```json
{"period": "all", "entries": [{"channel": {"id": "…", "name": "general"}, "count": 15044}, …]}
```

Sorted by `count` descending. May include channels that have since been deleted (`name: "unknown-channel"`).

### GET `/api/guilds/{gid}/channels/{cid}`

**Tier:** harmless

One channel's activity over the window: totals, share of the guild, trend, a time series, top posters, and a weekday split. There is no hour-of-day breakdown: `stats.db` records hours per user, not per channel.

Query: `period` (default `month`), `limit` (top posters, default **10** — see Conventions).

```json
{
  "channel": {"id": "…", "name": "general"},
  "period": "month",
  "bucket": "day",
  "start": "2026-09-10",
  "totals": {"messages": 1234, "words": 9876, "chars": 54321, "posters": 42},
  "share": 0.183,
  "trend": {"recent": 1234, "prior": 1100, "pct": 12.2},
  "series": [{"day": "2026-09-10", "count": 40}, …],
  "top": [{"user": {…}, "count": 300}, …],
  "weekdays": [120, 130, 90, 80, 150, 200, 210]
}
```

- `bucket` / `start` / `series` — see **Series bucketing** under Conventions. `series[].count` is the channel's message count in that bucket.
- `totals` — message, word, and character sums in the window; `posters` is the number of distinct users who posted.
- `share` — float 0–1, this channel's messages divided by the guild's messages in the same window; `0.0` when the guild has none. (Unlike `/members/{uid}`'s `pct_of_server`, this is a fraction, not a percentage.)
- `trend` — the last N days (`recent`) vs the N days before that (`prior`), N being the period length (7, 30, or 365) — `/overview`'s trend with the window following `period`. `pct` is the percentage change rounded to one decimal, or `null` when `prior` is 0. `trend` itself is `null` for `period=all`.
- `top` — users by message count in the window, descending, capped at `limit`.
- `weekdays` — 7 ints, message counts per UTC weekday, Monday first (same indexing as `/activity`). Sums to `totals.messages`.
- A channel that has been deleted but has recorded history still returns normally, with `name: "unknown-channel"`; so does a cached channel with no messages (all zeros, empty lists). **Errors:** `400 {"error": "invalid channel id"}` for a non-integer `{cid}`; `404 {"error": "unknown channel"}` when the channel is neither cached in this guild nor present in its stats for any period.

### GET `/api/guilds/{gid}/activity`

Hour-of-day × day-of-week activity heatmap data.

Query: `period` (default `month`).

```json
{
  "period": "month",
  "grid": [[0, 3, …, 12], …],
  "weekday_labels": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
  "hour_totals": [51, 40, …],
  "weekday_totals": [812, 790, …],
  "peak_hour": 20,
  "peak_weekday": 5,
  "total": 4801
}
```

- `grid` — 7 rows × 24 columns of message counts; row index is weekday (0 = Monday, matching `weekday_labels`), column index is UTC hour (0–23).
- `hour_totals` — 24 ints, `grid` summed over weekdays.
- `weekday_totals` — 7 ints, `grid` summed over hours.
- `peak_hour` / `peak_weekday` — indices of the busiest hour/weekday. Both are `0` when `total` is 0 (not `null`) — check `total` before treating them as meaningful.
- `total` — sum of the whole grid.

### GET `/api/guilds/{gid}/voice`

Voice-time leaderboard.

Query: `period` (default `all`), `limit`.

```json
{"period": "all", "entries": [{"user": {…}, "seconds": 88421}, …]}
```

Sorted by `seconds` descending.

### GET `/api/guilds/{gid}/growth`

Membership change plus message volume for the window.

Query: `period` (default `month`).

```json
{"period": "month", "joins": 14, "leaves": 6, "net": 8, "messages": 4801}
```

`net` is always `joins − leaves`.

### GET `/api/guilds/{gid}/members/{uid}`

**Tier:** harmless

Per-member statistics (all-time).

An unknown or departed member is **not** a 404: statistics are looked up regardless, so a user with no recorded data returns zeros with `user.name = "Unknown"`. Treat `total_messages == 0` together with `server_rank == null` as "no data".

```json
{
  "user": {"id": "…", "name": "…", "avatar": "…"},
  "total_messages": 9241,
  "total_words": 71204,
  "active_days": 210,
  "first_day": "2025-11-02",
  "server_rank": 1,
  "pct_of_server": 22.4,
  "words_per_msg": 7.7,
  "busiest_hour": 20,
  "voice_seconds": 88421,
  "reactions_given": 1204,
  "reactions_received": 990,
  "top_channels": [{"channel": {…}, "count": 5120}, …],
  "leveling": {"xp": 4820, "level": 12, "rank": 3},
  "economy": {"bits": 3150, "rank": 7, "streak": 4}
}
```

- `active_days` — number of distinct days with at least one message.
- `first_day` — the member's earliest recorded day, or `null` if none.
- `server_rank` — 1-based rank by all-time message count among users with recorded messages, or `null` if the member has none.
- `pct_of_server` — float, this member's share of the guild's all-time messages (0–100); `0.0` when the guild has no messages.
- `words_per_msg` — float; `0.0` when the member has no messages.
- `busiest_hour` — UTC hour (0–23) with the most messages, or `null` if the member has none.
- `top_channels` — every channel the member has posted in, sorted by count descending.
- `leveling` — `xp` (cumulative, from `xp.json`, defaults to `0`), `level` (derived via `level_from_xp`), and `rank` (1-based rank by `xp` among users with an `xp.json` entry, or `null` if the member has none).
- `economy` — `bits` (balance, from `economy.json`, defaults to `0`), `rank` (1-based rank by balance, or `null` if the member has no entry), and `streak` (consecutive-day payday streak; `0` for accounts predating the mechanic — backfilled lazily on the next payday — or whose streak was reset).
- **Note:** warnings are deliberately **not** included here. Warnings are spicy/mod-tier data; they live solely on `GET /api/guilds/{gid}/warnings` so this endpoint stays safely member-readable.

### GET `/api/guilds/{gid}/members/{uid}/series`

**Tier:** harmless

One member's messages and voice time over time.

Query: `period` (default `year`).

```json
{
  "period": "year",
  "bucket": "week",
  "start": "2025-10-06",
  "series": [{"day": "2026-01-05", "messages": 12, "voice_seconds": 3600}, …]
}
```

- `bucket` / `start` / `series` — see **Series bucketing** under Conventions. A bucket with only messages has `voice_seconds: 0`, one with only voice time has `messages: 0`.
- `messages` sums the member's messages across all channels; `voice_seconds` is voice-channel time in seconds.
- Like `/members/{uid}`, an unknown or departed member is not an error: the response has an empty `series`. **Errors:** `400 {"error": "invalid user id"}` for a non-integer `{uid}`.

### GET `/api/guilds/{gid}/quietest`

**Tier:** spicy

Least-active members over a fixed 30-day window (no `period` parameter). Tiered **spicy** to match the bot itself: the `stats` cog gates `.stats quietest` behind Manage Server (surfacing a "who's least active" call-out list is a moderation-adjacent view), so the API keeps it mod-tier for consistency.

Query: `limit`.

```json
{"entries": [{"user": {…}, "count": 0}, …]}
```

- Covers every **non-bot member currently in the guild's cache**, including members with zero messages — unlike the leaderboards, absence of data is the point here.
- Sorted by `count` ascending (quietest first), truncated to `limit` after sorting. Without a `limit` the full member list is returned — for a large guild, always pass one.

### GET `/api/guilds/{gid}/leveling`

**Tier:** harmless

XP leaderboard from the `leveling` cog.

Query: `limit`.

```json
{"entries": [{"user": {…}, "xp": 4820, "level": 12}, …]}
```

- Sourced from `xp.json` (not `stats.db`) — this is the leveling cog's own cumulative XP counter, independent of message-count stats.
- `entries` is sorted by `xp` descending, covering every user with an entry in `xp.json` (up to `limit`). No `period` parameter — XP is cumulative, not windowed.
- `level` is derived from the same level curve the bot itself uses (`total_xp_for_level`/`level_from_xp`, duplicated in `cogs/webapi.py` to avoid importing the `leveling` cog).
- Eventual consistency: `xp.json` is flushed to disk by the leveling cog roughly every 30 seconds, so values here can trail live activity by up to one flush interval.

### GET `/api/guilds/{gid}/economy`

**Tier:** harmless

Bits-balance leaderboard from the `economy` cog.

Query: `limit`.

```json
{"entries": [{"user": {…}, "bits": 3150, "streak": 4}, …]}
```

- Sourced from `economy.json` (not `stats.db`).
- `entries` is sorted by `bits` (balance) descending, covering every user with an entry in `economy.json` (up to `limit`). No `period` parameter.
- Economy balances save on every change, so this data is fresh (no flush-interval lag, unlike `/leveling`).
- `streak` — consecutive-day payday streak from the economy cog; `0` for accounts that predate the streak mechanic (backfilled lazily on the next payday) or whose streak was reset.

### GET `/api/guilds/{gid}/warnings`

**Tier:** spicy

Moderation warnings from the `warnings` cog, one entry per warned user.

Query: `limit`.

```json
{
  "entries": [
    {
      "user": {"id": "…", "name": "…", "avatar": "…"},
      "count": 2,
      "warnings": [
        {
          "reason": "spamming in #general",
          "moderator": {"id": "…", "name": "ModName", "avatar": "…"},
          "timestamp": "2026-06-01T14:22:00+00:00"
        },
        {"reason": "…", "moderator": {…}, "timestamp": "…"}
      ]
    }
  ]
}
```

- Sourced from `warnings.json` (not `stats.db`).
- `entries` is sorted by `count` (number of warnings) descending, covering every user with at least one warning (up to `limit`). No `period` parameter.
- `moderator` is resolved from the bot's live member cache the same way as `user`. If the moderator has since left the guild (or the cache is cold), it comes back as `{"id": "…", "name": "Unknown", "avatar": null}` rather than a literal `null`. `moderator` is only a literal `null` in the rare case the stored warning itself has no `moderator_id`.
- This endpoint is **spicy**: unlike `/members/{uid}`, its data is mod-tier and must not be exposed to ordinary members by a consumer.

### GET `/api/guilds/{gid}/security`

**Tier:** spicy

Cerberus (raid/spam defense) configuration and live lockdown status.

```json
{
  "mode": "shadow",
  "log_channel": {"id": "…", "name": "mod-log"},
  "exempt_roles": 2,
  "exempt_users": 1,
  "protected_roles": 1,
  "ai_assessment": false,
  "lockdown": {
    "active": false,
    "started_at": null,
    "expires_at": null,
    "remaining_seconds": 0,
    "stay_locked": false
  }
}
```

- Sourced from `cerberus.json` (not `stats.db`).
- `mode` — `"shadow"` (detect + alert only) or `"active"` (also takes action); defaults to `"shadow"` if unconfigured.
- `log_channel` — the configured Cerberus alert channel, or `null` if unset.
- `exempt_roles` / `exempt_users` / `protected_roles` — **counts only**, not the actual role/user lists — a consumer that needs the specifics is expected to be a mod using the bot's own `.cerberus exempt list` / `.cerberus protectedrole list` commands, not this API.
- `ai_assessment` — whether the guild has opted in (`.cerberus assess on`) to an advisory Claude second opinion on detection alerts; `false` if unset. When on, a detected member's flagged messages (and up to one image) are sent to the Anthropic API. It reflects the per-guild opt-in only, not whether an API key is configured on the bot, and it never affects enforcement.
- `lockdown.active` — whether a guild-wide lockdown is currently in effect.
- `lockdown.remaining_seconds` — seconds until auto-lift, `0` if not active or if `stay_locked`.
- `lockdown.stay_locked` — `true` when the lockdown has no `expires_at` (a repeat-trigger lockdown that holds until a mod runs `.cerberus unlock`), matching the same "stay locked" semantics as `cogs/cerberus.py`'s `_start_lockdown`.
- **Note:** the lockdown's internal `channel_overwrites`/`protected_role_overwrites` restore-snapshot maps are never exposed here — they're an internal restoration mechanism, not status information.

### GET `/api/guilds/{gid}/palantir`

**Tier:** spicy

Palantir (surveillance/audit logging) **configuration** plus a cached-message **count**. This is the API's surveillance boundary: palantir's own `palantir_messages.json` caches message content, author ids, attachment URLs, and edit pre-images for its delete/edit-log embeds, and a `palantir_attachments/` directory holds archived attachment bytes — **none of that is ever exposed through this API**. This endpoint reads `palantir_messages.json` solely to take `len()` of the guild's cached-message dict; it never reads or returns a cached entry's content, author, or attachment URL, and never touches `palantir_attachments/` at all.

```json
{
  "log_channel": {"id": "…", "name": "audit-log"},
  "enabled": true,
  "archive_attachments": false,
  "muted_categories": ["voice"],
  "cached_messages": 4213
}
```

- Sourced from `palantir.json` (config) and `palantir_messages.json` (**count only**, via `len()`).
- `log_channel` — the configured surveillance-log channel, or `null` if unset.
- `enabled` — the `palantir enable`/`disable` switch (defaults to `true` for a guild that never toggled it). Logging only happens when this is `true` **and** `log_channel` is set; `disable` keeps the channel, so a `false` here with a non-null `log_channel` is "paused", not "unconfigured".
- `archive_attachments` — whether attachment archiving to `palantir_attachments/` is on for this guild.
- `muted_categories` — the guild's `disabled_categories` list (e.g. `"messages"`, `"voice"`, `"roles"`, `"modactions"`, `"invites"`, `"server"`, `"members"`, `"tickets"`) — categories currently *not* being logged.
- `cached_messages` — integer count of messages currently held in palantir's on-disk content cache for this guild (used internally for edit/delete diffing); **never** a preview, sample, or list of the cached entries themselves.

### GET `/api/guilds/{gid}/verification`

**Tier:** spicy

Verification role-grant configuration.

```json
{
  "granter_role": {"id": "…", "name": "Verifier"},
  "target_role": {"id": "…", "name": "Member"},
  "welcome_channel": {"id": "…", "name": "welcome"},
  "welcome_enabled": true
}
```

- Sourced from `verification.json` (not `stats.db`).
- `granter_role` — the role required to run `.verify`, or `null` if unset.
- `target_role` — the role `.verify` grants, or `null` if unset.
- `welcome_channel` — the channel a welcome greeting is posted to on a successful `.verify`, or `null` if unset.
- `welcome_enabled` — mirrors `cogs/verification.py`'s own semantics: `welcome_channel_id is not None`. `.verification welcome disable` clears `welcome_channel_id` to `null`, which is exactly how the cog itself represents "welcome messages off" (there is no separate enabled/disabled flag).

### GET `/api/guilds/{gid}/moderation`

**Tier:** spicy

Moderation configuration: the configured mod-log channel plus the guild's currently-locked channels.

```json
{
  "mod_log_channel": {"id": "…", "name": "mod-log"},
  "locked_channels": [{"id": "…", "name": "general"}]
}
```

- `mod_log_channel` — sourced from `mod_log.json` (not `stats.db`); the channel `.modlog set` points at, or `null` if unset.
- `locked_channels` — every channel currently held by `.lock` (or a watchdog lockdown, which reuses the same mechanism), sorted by name. No `limit` parameter.
- **Note:** `channel_locks.json`'s values are the pre-lock permission-overwrite snapshots `.unlock`/lockdown-lift restore verbatim — an internal restoration mechanism, not status information, and never exposed here. Only the file's keys (locked channel ids) are read.
- **Limitation:** `channel_locks.json` is keyed by channel id only, with no guild id alongside it. A locked channel the bot can no longer resolve (deleted, or the guild's channel cache is cold) can't be attributed to any guild, so it's silently omitted from every guild's `locked_channels` — including the guild it actually belongs to.

### GET `/api/guilds/{gid}/features`

**Tier:** spicy

Per-guild `.feature` toggle state, one entry per toggleable cog.

```json
{
  "cogs": [
    {"name": "aidetect", "enabled": true, "globally_disabled": false},
    {"name": "leveling", "enabled": false, "globally_disabled": false},
    …
  ]
}
```

- `cogs` lists every toggleable cog, sorted by name. The list mirrors the bot's own `.feature list` exactly: every `cogs/*.py` except `__init__`/`storage` (not real cogs) and `management`/`help` (infra, can't disable themselves into inaccessibility) — including cogs whose behavior ignores the toggle entirely (e.g. `webapi` itself, which has no `cog_enabled` gate; toggling it is a no-op).
- `enabled` — this guild's `.feature enable`/`disable` state, sourced from `management.json`'s `guilds.<gid>.disabled_cogs`. Fails open (`true`) if `management.json` is missing or has no entry for this guild, matching `Management.is_cog_enabled`'s own fail-open semantics.
- `globally_disabled` — whether the cog's extension (`cogs.<name>`) is in `management.json`'s `global.disabled_extensions`, meaning the bot owner has unloaded it entirely — it isn't running at all, for any guild, regardless of `enabled`. A cog is effectively available iff `enabled` **and not** `globally_disabled`.
- Sourced from `management.json` (not `stats.db`). No `limit` parameter.

### POST `/api/guilds/{gid}/export`

**Tier:** spicy

Starts an on-demand CSV export of the guild's messages from the last `weeks` weeks (4 by default), scanning every channel and thread the bot can read live via `channel.history` — never palantir's cache. Runs as a background job; poll `GET .../export` for progress and fetch the result from `GET .../export/download` once it's `done`.

Request body:

```json
{"requested_by": "234567890123456789", "weeks": 4}
```

- `weeks` is optional: an integer 1–12. Missing, non-numeric, or out-of-range values silently fall back/clamp (see the Conventions section above) — this field is never validated into a `400`.

Response (`202`, job just started):

```json
{
  "state": "running",
  "guild_id": "112233445566778899",
  "requested_by": "234567890123456789",
  "origin": "web",
  "weeks": 4,
  "started_at": "2026-09-07T14:02:11+00:00",
  "finished_at": null,
  "expires_at": null,
  "sources_scanned": 0,
  "sources_skipped": 0,
  "messages": 0,
  "bytes": null,
  "filename": null,
  "error": null
}
```

- `requested_by` must be the decimal snowflake of the user *initiating* the export, sourced by the consumer from its own authenticated session — **never** taken from user-editable input. The bot re-verifies this live against the guild's current member/permission state on every call (a web session's cached rights can go stale between login and click); it does not trust the caller's own authorization decision. This does **not** extend to `weeks` — that field is advisory input, not a security parameter, and is simply clamped rather than authorization-checked.
- Permitted iff `requested_by` is the bot's owner, or a current member of the guild with Manage Server (which covers Administrator and the guild owner) — otherwise `403 {"error": "not permitted"}`.
- One job per guild, held **in memory only** — a bot restart loses it, with no error surfaced until the next poll comes back `idle`.
- A running job blocks a new start with `409 {"error": "already running", "job": {…}}` (the current job doc, so the caller can start polling immediately, including the *running* job's own `weeks`); a **finished** job does not block — starting again replaces it.
- If the export would exceed 64 MiB, or 150,000 rows (a separate memory guard, independent of the byte cap), it aborts with `state: "error"` rather than truncating — retry with a smaller `weeks` value.
- `403 {"error": "export disabled"}` if the guild has `.feature disable export`.
- `503 {"error": "export unavailable"}` if the `export` cog isn't loaded.

### GET `/api/guilds/{gid}/export`

**Tier:** spicy

Current export job status for the guild.

```json
{
  "state": "done",
  "guild_id": "112233445566778899",
  "requested_by": "234567890123456789",
  "origin": "web",
  "weeks": 4,
  "started_at": "2026-09-07T14:02:11+00:00",
  "finished_at": "2026-09-07T14:04:47+00:00",
  "expires_at": "2026-09-07T15:04:47+00:00",
  "sources_scanned": 9,
  "sources_skipped": 1,
  "messages": 4832,
  "bytes": 612044,
  "filename": "export-112233445566778899-20260907T1404Z.csv",
  "error": null
}
```

- No job yet (or the previous one expired/was lost to a restart): `{"state": "idle"}`.
- `state` is `"running"` while scanning (`sources_scanned`/`sources_skipped`/`messages`/`bytes` update live, so this doubles as progress polling), `"done"` once the download has something to serve, or `"error"` with `error` set to a message (e.g. exceeding the 64 MiB cap) and `filename: null`.
- A `done` or `error` job is only kept for **60 minutes** past `finished_at` (`expires_at`); after that this endpoint reports `idle` again and the download 404s.
- `503 {"error": "export unavailable"}` if the `export` cog isn't loaded.

### GET `/api/guilds/{gid}/export/download`

**Tier:** spicy

Downloads the finished export as CSV. The only endpoint in this API that returns message content.

Query parameters:

- `requested_by` (**required**) — the decimal snowflake of the user downloading, e.g. `?requested_by=234567890123456789`.

```
200 OK
Content-Type: text/csv; charset=utf-8
Content-Disposition: attachment; filename="export-112233445566778899-20260907T1404Z.csv"
```

```csv
timestamp,channel,author_id,author,content,message_id,attachment_urls
2026-09-06T09:14:22.104+00:00,general,234567890123456789,Alice,"hello, world",345678901234567890,
2026-09-06T09:15:03.881+00:00,general,345678901234567890,Bob,'=1+1 looks like a formula,345678901234567891,https://cdn.discordapp.com/attachments/…/img.png
```

- Columns: `timestamp, channel, author_id, author, content, message_id, attachment_urls`. Encoded UTF-8 with a leading BOM (for Excel); a cell in `channel`/`author`/`content` starting with `= + - @` is prefixed with `'` to neutralize spreadsheet formula injection.
- `Content-Disposition` filename pattern: `export-<gid>-<YYYYMMDDTHHMMZ>.csv`.
- `requested_by` follows the same rules as on export start: sourced by the consumer from its own authenticated session, **never** from user-editable input, and re-verified live against the guild's current member/permission state on every download — so a user whose Manage Server was removed after login can no longer fetch message content with a still-valid web session.
- Permitted iff `requested_by` is the bot's owner, or a current member of the guild with Manage Server (which covers Administrator and the guild owner) — otherwise `403 {"error": "not permitted"}`. This checks the downloader's **current** rights, not that they started the job: any currently permitted user may download a finished export, whoever requested it.
- `400 {"error": "invalid requested_by"}` if `requested_by` is missing or isn't an integer. The parameter is mandatory, so a client can't skip the check by omitting it.
- **Breaking change:** earlier versions of this endpoint took no `requested_by`; a client that still omits it now gets `400` instead of the CSV.
- Checked in this order: guild (`400`/`404`), then `requested_by` (`400`), then permission (`403`), then the `export` cog and job (`503`/`404`).
- `404 {"error": "no export"}` if there's no finished, unexpired job for this guild (never started, still running, errored, or past its 60-minute TTL).
- `503 {"error": "export unavailable"}` if the `export` cog isn't loaded.

### GET `/api/users/{uid}/reminders`

**Tier:** self

The API's **first endpoint outside `/api/guilds/{gid}/...`** — reminders are a user-scoped, not guild-scoped, resource (see `cogs/reminders.py`), so this path takes a bare `{uid}` with no guild in it at all. A consumer must derive `{uid}` from its own authenticated session, never from user input — see the `self` tier definition above.

A user's own pending (not-yet-fired) reminders.

```json
{
  "reminders": [
    {
      "id": 3,
      "fire_at": "2026-07-18T12:00:00+00:00",
      "text": "walk the dog",
      "channel": {"id": "123456789012345678", "name": "general"},
      "guild": {"id": "…", "name": "…", "icon": null}
    }
  ]
}
```

- Sourced from `reminders.json` (not `stats.db`), filtered to `user_id == {uid}`.
- `reminders` — sorted by `fire_at` ascending (soonest first), matching the order the bot's own `.reminders` command lists them in.
- No `limit` parameter: the bot caps pending reminders at 10 per user (`MAX_REMINDERS_PER_USER` in `cogs/reminders.py`), so the full list is already short.
- `fire_at` is ISO8601 UTC with an explicit offset (`datetime.fromtimestamp(..., tz=timezone.utc).isoformat()`), the same format `/warnings`' `timestamp` uses — not the raw Unix float `reminders.json` stores on disk.
- `id` is a **plain JSON integer**, a documented exception to the string-snowflake rule above: it's a small per-reminder counter (`reminders.json`'s `next_id`), not a Discord snowflake, so it never approaches the 2^53 precision boundary and doesn't need string encoding.
- `channel` is resolved via the bot's **global** `self.bot.get_channel` (this endpoint has no guild to scope a lookup to, unlike the Channel object described above, which uses `guild.get_channel`):
  - a resolvable guild channel — `{"id": "…", "name": channel.name}`, with `guild` set to that channel's Guild object.
  - a resolvable but guild-less channel (a cached DM channel) — `{"id": "…", "name": "DM"}`, with `guild: null`.
  - unresolvable (deleted, or not in cache) — `{"id": "…", "name": "unknown-channel"}`, with `guild: null`.
  - `channel.id` is always a string, per the snowflake convention, regardless of which case applies.
- **Errors:** `400 {"error": "invalid user id"}` for a non-integer `{uid}`, mirroring `/members/{uid}`'s parsing. An unknown `{uid}` (the bot has never seen this user) or a user with no pending reminders is **not** an error — both return `{"reminders": []}`, the same "absence isn't an error" semantics `/members/{uid}` uses for stats. The guild-specific error rows (`400 invalid guild id`, `404 unknown guild`) don't apply — this endpoint has no `{gid}`.

---

### GET `/api/guilds/{gid}/llm-usage`

**Tier: manager.** What the Claude-backed features cost in this guild, estimated from counted tokens.

Query: `requested_by` (required, see the manager tier), `period` = `week` | `month` (default) | `year` | `all` (everything on file, 400 days at most).

```json
{
  "period": "month",
  "since": "2026-12-07",
  "days": [
    {"day": "2026-12-07", "cost": 0.4312, "calls": 41, "failed": 1, "input": 81234, "output": 9120, "cache_read": 40112, "cache_write": 6021, "searches": 4}
  ],
  "features": [
    {"feature": "Chat", "model": "claude-opus-5-5", "cost": 0.3101, "calls": 30, "failed": 1, "input": 51234, "output": 7120, "cache_read": 40112, "cache_write": 6021, "searches": 4}
  ],
  "totals": {"cost": 0.4312, "unpriced": false, "calls": 41, "failed": 1, "input": 81234, "output": 9120, "cache_read": 40112, "cache_write": 6021, "searches": 4}
}
```

- Counting starts when the bot first runs a version that has it; `since` is the first UTC day on file with data for this guild (`null` if none), independent of `period`. Nothing is backfilled.
- `days` lists only UTC days with data, oldest first. `features` has one row per feature **and serving model**, most expensive first; `feature` is the caller's log name (`Chat`, `Summary`, `Catchup`, `Explain`, `Stats/Wrapped`, `Chat/listen`, `Chat/tidy`, `Chat/names`, `Cerberus/assess`; `Reminders` only in `/api/llm-usage`, under `"global"`).
- `cost` is USD, list price, computed at request time from a price table in `cogs/llm.py` — an estimate, not an invoice. A model without a known price (e.g. one a server-side fallback answered with) has `cost: null`, contributes nothing to the sums, and sets `totals.unpriced`.
- `calls` counts finished requests of a feature, `failed` those that produced no usable answer. A failed call may carry no tokens: a timeout reports none, and neither does a structured answer (Wrapped, Cerberus, reminders) that fails validation, although it was billed — so the estimate runs slightly low when calls fail. `input` excludes cached tokens (`cache_read`, `cache_write`). `searches` are web searches.
- `503 {"error": "llm unavailable"}` if the helper can't be imported.

### GET `/api/llm-usage`

**Tier: owner**, enforced: `requested_by` must be the bot owner. Same shape and query as above, over every guild plus the calls that belong to none (natural-language reminders), with one more key:

```json
"scopes": [
  {"scope": "123456789012345678", "guild": {"id": "123456789012345678", "name": "Example", "icon": null}, "cost": 0.4312, "calls": 41, "failed": 1, "input": 81234, "output": 9120, "cache_read": 40112, "cache_write": 6021, "searches": 4},
  {"scope": "global", "guild": null, "cost": 0.0021, "calls": 9, "failed": 0, "input": 4100, "output": 610, "cache_read": 0, "cache_write": 0, "searches": 0}
]
```

`guild` is `null` for `"global"` and for a guild the bot has left. The prompt checks (`/evals`) count under `"global"` as the features `Evals/reply`, `Evals/listen`, `Evals/tidy` and `Evals/names`.

### GET `/api/evals`

**Tier: owner** (not enforced here, like `/health`; no `requested_by`). The prompt checks: invented cases (`evals/cases.json`, never real data) that send Kurisu's memory requests to Claude exactly as the live features build them (same prompts, model, effort, token limit and answer schema) and judge the answer with the live code that decides what is stored; where that code would drop a wrong note anyway, also on what the model proposed. Four kinds: `reply` (a note she writes at the end of an answer: what the code would store), `listen` (notes from overheard chat), `tidy` (the suggestions a notes review keeps), `names` (whether a note names a member who opted out). Every run costs money.

```json
{
  "state": "idle",
  "ready": true,
  "cases": 30,
  "kinds": {"reply": 11, "listen": 8, "tidy": 6, "names": 5},
  "requests": 99,
  "progress": null,
  "last": {
    "started": "2026-12-08T18:00:00+00:00",
    "finished": "2026-12-08T18:21:40+00:00",
    "runs": 3,
    "cases": [
      {"id": "reply-self-fact", "kind": "reply", "title": "Reply: a lasting fact about themselves is noted under the writer", "passed": 3, "runs": 3, "failures": []},
      {"id": "tidy-contradiction", "kind": "tidy", "title": "Tidy: two contradicting notes are merged into the current state", "passed": 2, "runs": 3,
       "failures": ["run 2: expected a rewrite of notes [1, 2] with 'mountain dew', got delete [1]; expected no delete suggestion, got delete [1]. Answer: {\"suggestions\": [{\"action\": \"delete\", …}]}"]}
    ],
    "passed": 29,
    "total": 30,
    "requests": 92,
    "tokens": {"input": 310230, "output": 61200, "cache_read": 0, "cache_write": 0, "searches": 0},
    "cost": 3.7124,
    "stopped": null
  },
  "retry_after": null
}
```

- `state`: `running` while a run is going on, else `idle`. `ready`: whether the bot has an Anthropic API key (without one a run is refused).
- `cases`, `kinds`: the cases on file, and how many of each kind (kinds without cases are left out).
- `requests`: the most requests a run with the default 3 runs per case can make: one per case run, plus a names check for a `reply` case with an opted-out member and up to two for such a `listen` case. Most runs make fewer.
- `progress`: `{"done", "total"}` in case runs (cases × runs) while running, else `null`.
- `last`: the last finished run, `null` before the first; kept in `prompt_evals.json`, so it survives a restart. `started`/`finished` are ISO 8601 UTC. Per case, `passed` is how many runs passed and `runs` how many were made (fewer only when the run stopped early); `failures` holds one line per failed run, at most 600 characters each: `"run N: <reason>. Answer: <the model's answer, at most 300 characters>"`, `"run N: unusable answer (<why>). Answer: …"`, or `"run N: unavailable (<reason>)"` when a request failed. **The answer is model output from invented chat: untrusted text, to be escaped.** Top-level `passed` counts the cases whose every run passed, `total` the cases; `requests` the requests sent; `tokens` and `cost` (USD, estimated with the same price table as `/llm-usage`, `null` if a model has no price) cover what went through the usage statistics, failed but billed requests included. `stopped` is `null`, or `"no key or the API is down"` when the first three requests all failed and the run stopped there.
- `retry_after`: seconds until the cooldown (10 minutes after a finished run) allows the next run, `null` when a run may start now or one is running. A run that stopped early, or sent no request at all, starts no cooldown; one cut short by a reload, a restart or an error after it sent requests does, though it leaves no result. When the last run ended is kept in `prompt_evals.json` too.
- `503 {"error": "evals unavailable"}` if the runner can't be imported or the case file is unusable.

### POST `/api/evals`

**Tier: owner**, like the `GET`. Starts a run in the background and answers `202 {"state": "running"}`; poll the `GET` for progress and the result.

Body (optional; a JSON object, both fields optional): `runs` (integer 1 to 5, default 3), `kinds` (a non-empty list of `reply`, `listen`, `tidy`, `names`; default every kind).

Refused with `400` (`invalid runs`, `invalid kinds`, `no cases`), `409 {"error": "busy"}` while a run is going on, `409 {"error": "unavailable"}` without an API key, `409 {"error": "early", "retry_after": <seconds>}` within the cooldown, `503 {"error": "evals unavailable"}`.

The run belongs to the webapi cog: `.cog reload webapi` or a restart cancels it, and no result of it is kept (only when it ended, for the cooldown). It never touches a guild, a note, `chat_memory.json` or any quota; its requests show up in `/llm-usage` under `"global"` (`Evals/<kind>`). The bot logs the start and the counts (case ids only, never case text or answers); the chat cog's info lines about the run's invented server are left out of the log while it runs. The same checks run from a terminal with `python scripts/prompt_eval.py` (see the README).

### GET `/api/guilds/{gid}/memory`

**Tier: manager.** Kurisu's chat notes for this guild. Query: `requested_by` (required).

```json
{
  "enabled": true,
  "listening": true,
  "note_limit": 200,
  "channels_counted_at": "2026-12-07T19:30:02.118000+00:00",
  "channels": [
    {"id": "…", "name": "general", "category": "Text", "excluded": false, "eligible": true, "heard": 34, "read_limit": 200},
    {"id": "…", "name": "bot_spam", "category": null, "excluded": true, "eligible": true, "heard": 6, "read_limit": null},
    {"id": "…", "name": null, "category": null, "excluded": true, "eligible": false, "heard": 0, "read_limit": null}
  ],
  "notes": [
    {"id": 14, "text": "Only drinks Dr Pepper.", "about": {"id": "…", "name": "Rin", "avatar": "…"}, "by": {"id": "…", "name": "Rin", "avatar": "…"}, "source": "auto", "channel": null, "ts": "2026-12-06T18:02:11+00:00", "mod": null},
    {"id": 12, "text": "Called Doc by everyone.", "about": {"id": "…", "name": "Rin", "avatar": "…"}, "by": {"id": "…", "name": "Mayu", "avatar": "…"}, "source": "auto", "channel": null, "ts": "2026-12-05T20:14:40+00:00", "mod": {"by": {"id": "…", "name": "ModName", "avatar": "…"}, "at": "2026-12-06T09:30:00+00:00"}}
  ],
  "reach": {"ceiling": 60000, "server": 4210, "largest": 9120, "all": 31800, "notes": 212, "review_reads": 212},
  "optout": [
    {"id": "…", "name": "Okabe", "present": true, "shown": ["Okabe", "okabe_r", "Hououin"], "self": ["Okarin"], "mod": ["Kyouma"], "seen": ["Mad Scientist"]},
    {"id": "…", "name": null, "present": false, "shown": [], "self": [], "mod": [], "seen": []}
  ]
}
```

- `notes` is newest first (`ts` is `null` only for a note whose stored time is unusable). `about` is the member the note is about, or `null` for a note about the server; `by` is the member whose message produced it (`source: "auto"`, written by Kurisu while answering that member, or `source: "listen"`, written by her from a public channel she read on her own) or the mod who entered or last edited it (`source: "mod"`). A note with `source` `auto` or `listen` whose `by` differs from `about` came from what `by` said about `about` (Kurisu may note a harmless lasting thing someone says about another member; it is stored only when the bot could tell exactly who was meant: a name no other member of the server has, or a mention; never about a member who opted out, and no note of any kind is stored that names or refers to one, see `optout`), so a consumer can word it as "from a message by …" as for any other note. `mod` is `{"by": <user object>, "at": <ISO 8601 or null>}` for the last time a mod entered, edited or approved (a tidy-up rewrite) the text, whatever `source` is now: it stays when Kurisu later replaces the note with what the member said, so `source: "auto"` plus a `mod` means "adjusted by a mod before". `null` where there is no record: no mod ever touched the text, or a `source: "mod"` note from before the bot kept this record (it then gets one when Kurisu replaces it); information only, it changes nothing about the note. `channel` is `{"id", "name"}` for a `listen` note (`name` is `null` once the channel is gone); a `listen` note a mod edited becomes `source: "mod"` and keeps its `channel`, so `source: "mod"` plus a `channel` means "originally overheard there". Otherwise `null`. `about`, `by` and `mod.by` are [user objects](#shared-objects); someone who left has `name: "Unknown"`.
- `enabled: false` means she neither reads nor takes notes; the stored ones are kept. `listening` says whether she also takes notes from public channels on her own; it only has an effect while `enabled` is true.
- `channels` lists, in the server's channel order, every text channel she could listen in (`eligible: true`: a plain text channel @everyone can see, not age-restricted, whose history she can read), each with whether a mod `excluded` it; after them every excluded channel that no longer qualifies or was deleted (`eligible: false`, `excluded: true`, `name`/`category` `null` once the channel is gone), so a stale exclusion can still be lifted. `category` is the channel's category name or `null`. `heard` is how many usable lines the channel had in the 6 hours before `channels_counted_at` — lines a run would actually send: messages of members (not bots, no system messages, not empty), opted-out members left out, a member's repeated identical message counted once; at most 200, since that is as far back as she reads. `read_limit` is how many of the channel's newest messages a run would read by those counts: 200 for the channel with the most, 100 for the others up to the tenth, `null` where she wouldn't read at all (excluded, not eligible, no lines, or past the tenth). Both come from her last read of the channels (an automatic check every 30 minutes while a run is due, or a manual run), are not live counts, and are `0`/`null` for a channel that wasn't part of it. Both are `0`/`null` in an older bot that predates them. The field is **absent** (not empty) while the running `chat` cog predates it; a consumer should then hide the section.
- `reach` says how much of the notes fits into one request, sizes in characters, counted the way the bot counts them against its ceiling (each note's line as sent plus a line break): `ceiling` is that limit; `server` the notes about the server, which go into every conversation; `largest` the server notes plus the notes of the member whose notes take the most room, the biggest block one member's conversation can need; `all` every note of the guild as a review sends them; `notes` how many notes there are; `review_reads` how many of them a review would read now (fewer than `notes` only when `all` is over the ceiling, and then the oldest). Past the ceiling a conversation gets the newest notes and leaves the oldest out; nothing is deleted. A moderator's note counts like any other. The key is **absent** while the running `chat` cog predates it.
- `optout` lists every member who opted out (`/mynotes optout`), sorted by display name, those who left last; `[]` if nobody did. No note may name them: before a note is stored, Claude (`claude-fable-5-2`, shown as `Chat/names` in the usage statistics) is asked whether it names or refers to one of them, given all their names; when that fails, a whole-word match of any of the names decides. `id` is the user id as a string; `name` their current display name and `present` whether they are on the server (`null`/`false` once they left: they keep their entry, but are ignored while absent); `shown` their current display, account and global name without repeats (`[]` once they left); `self` the names they entered themselves (`/mynotes names`), `mod` the names moderators entered (`PUT .../optout/{uid}/names`), `seen` earlier display, account and global names the bot saw them change while opted out, oldest first. Each list holds at most 10 names of 3 to 32 characters. Members entered `self` themselves and know that moderators see it. The names are member-written text: escape them. The key is **absent** while the running `chat` cog predates it.
- `channels_counted_at` (ISO 8601, UTC) is when she last read the channels, which `heard` and `read_limit` refer to; `null` until the first read since the bot or the `chat` cog started (the counts are in memory only), and in an older bot.
- `503 {"error": "chat unavailable"}` if the `chat` cog isn't loaded (all memory endpoints).

### PUT `/api/guilds/{gid}/memory`

**Tier: manager.** Body `{"requested_by": "<uid>"}` plus `"enabled": true|false`, `"listening": true|false` or both → `{"enabled": …, "listening": …}` (the state after the change). `400 {"error": "invalid enabled"}` / `{"error": "invalid listening"}` if a given key isn't a JSON boolean, `invalid enabled` also if neither is given.

### PUT `/api/guilds/{gid}/memory/channels/{cid}`

**Tier: manager.** Body `{"requested_by": "<uid>", "excluded": true|false}` → `200` with the channel's entry as in `channels` above (`{"id", "name", "category", "excluded", "eligible", "heard", "read_limit"}`), after the change. Lifting a stale exclusion (`eligible: false`) answers with `excluded: false, eligible: false, heard: 0, read_limit: null`; the channel then no longer appears in `channels`.

- `400 {"error": "invalid channel id"}` if `{cid}` isn't an integer, `{"error": "invalid excluded"}` if `excluded` is missing or isn't a JSON boolean.
- `404 {"error": "unknown channel"}` if `{cid}` is in neither part of `channels` — only a channel she could listen in, or one already excluded, can be switched.
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

### PUT `/api/guilds/{gid}/memory/optout/{uid}/names`

**Tier: manager.** Body `{"requested_by": "<uid>", "names": ["…", …]}` replaces the names moderators keep for the opted-out member `{uid}` (`mod` in `optout` above) → `200` with that member's entry as in `optout` (`{"id", "name", "present", "shown", "self", "mod", "seen"}`), after the change. Each name is cleaned (whitespace collapsed, angle brackets and invisible characters removed) and repeats (case and a leading `@` aside) are dropped; `[]` clears the list. The other lists are not touched. The bot logs who changed the list and how many names it holds, never the names.

- `400 {"error": "invalid user id"}` if `{uid}` isn't a positive integer, `{"error": "invalid names"}` if `names` is missing or not a list, has more than 10 entries, or an entry isn't text of 3 to 32 characters once cleaned or holds 15 or more digits in a row (a mention such as `<@123…>` or a pasted user id: never a name).
- `404 {"error": "unknown member"}` if that user has not opted out in this guild (also a member who left keeps their entry and can be edited).
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

### POST `/api/guilds/{gid}/memory/listen`

**Tier: manager.** Body `{"requested_by": "<uid>"}`. Starts a listening run now, the same as `/memory listen now` in Discord, and answers `202 {"state": "running"}` at once; the run itself takes up to about 3 minutes, so poll the `GET` below until `state` is `idle`.

The automatic run, once 6 hours have passed since the last run, reads the channels every 30 minutes and goes ahead only when they hold at least 20 usable lines from the last 6 hours; a manual run ignores the interval and needs only 5. Both read the same way: every channel she may listen in (`eligible` and not `excluded` in `/memory`'s `channels`), up to 200 messages of the last 6 hours each, keep the 10 with the most usable lines (200 from the busiest, the newest 100 from each of the others), and send a request only if at least the minimum of usable lines remains. Opted-out members, the character limit and the note rules apply as always. It books the run before reading anything (the next automatic run is 6 hours later at the earliest) and costs as much as an automatic one.

- `409 {"error": "disabled"}`: chat is disabled for the guild, the bot has no API key, or memory is off.
- `409 {"error": "off"}`: listening is off.
- `409 {"error": "busy"}`: a run is going on in this guild (automatic, or started from Discord or here).
- `409 {"error": "early", "retry_after": <int>}`: at most one manual run per guild every 15 minutes, counted from the last run of either kind; `retry_after` is the seconds left.
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

The bot logs `listening run started by mod <requested_by> in guild <gid> (web)` and the outcome — never what was read. If the `chat` cog is reloaded while the run goes on, the run is cut short and discarded: it stores no further note and is not logged (a note it stored before the reload was saved then and stays), and the reloaded cog answers the `GET` below with `idle` and its last logged run; the booking still counts for the cooldown.

### GET `/api/guilds/{gid}/memory/listen`

**Tier: manager.** Query `requested_by`. The listening state of the guild:

```json
{
  "state": "running",
  "last": {"outcome": "ok", "lines": 312, "channels": 4, "notes": 1, "at": "2026-12-07T19:12:03.512000+00:00", "via": "web", "min_lines": 5, "note_ids": [41]},
  "retry_after": 840
}
```

- `state`: `running` while a run (automatic or manual) is going on in the guild, else `idle`. It is `running` from the moment the `POST` above has answered `202`.
- `last`: the last booked run, or `null` if there never was one. It is the newest entry of the run log stored with her notes, so it survives restarts. A run is booked when a mod starts it, and an automatic one only once its read found enough lines — an automatic check that found too few is not a run and isn't logged. `outcome` is `ok` (the request went through; `notes` is how many it kept, possibly 0, and `note_ids` their ids), `quiet` (fewer usable lines than `min_lines`, which is 5 for a manual run and 20 for an automatic one; nothing was sent), `failed` (the request didn't go through; nothing was kept), or `off` / `disabled` (a mod switched listening or memory off while it ran, before it stored a note; one that had already stored a note stays `ok` with the notes it stored and keeps no further one). `lines` is the number of usable lines in the transcript and `channels` how many channels they came from (both as far as the run got). `at` is when it ended (ISO 8601, UTC). `via` is `discord` or `web` for a run a mod started, `auto` for the automatic one.
- `retry_after`: seconds until the 15-minute cooldown allows a manual run, `0` if it does now (the other refusals of the `POST` aren't reflected here).
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

### GET `/api/guilds/{gid}/memory/listen/report`

**Tier: manager.** Query `requested_by`, optional `days` (an integer, default `7`, clamped to 1–30; anything else falls back to 7 silently, like `period` elsewhere). What listening did and cost over the last `days` UTC days, today included:

```json
{
  "days": 7,
  "model": "claude-fable-5-2",
  "effort": "medium",
  "totals": {"runs": 9, "lines": 2140, "notes": 5, "notes_kept": 3, "notes_edited": 1, "notes_deleted": 1, "calls": 9, "input": 141020, "output": 18230, "cost": 1.8574, "cost_per_kept_note": 0.6191},
  "per_day": [
    {"day": "2026-12-06", "runs": 4, "lines": 980, "notes": 2, "calls": 4, "input": 63100, "output": 8020, "cost": 0.8256}
  ],
  "runs": [
    {"at": "2026-12-07T19:12:03.512000+00:00", "via": "auto", "outcome": "ok", "lines": 312, "channels": 4, "notes": 1, "min_lines": 20, "note_ids": [41], "notes_kept": 1, "notes_edited": 0, "notes_deleted": 0}
  ]
}
```

- `model` and `effort` are what listening runs on now (not necessarily what every run in the window used).
- Runs come from the run log stored with her notes (the last 200 booked runs per guild, see `last` above) and count on the UTC day of their `at`. `runs` is newest first and holds at most 20 of them; `totals` and `per_day` cover all runs in the window. Fields as in `last`.
- What became of a run's notes, by id: `notes_kept` — the note is still there as hers (`source: "listen"`); `notes_edited` — it is still there but a mod changed it (`source: "mod"`); `notes_deleted` — it is gone. Per run and summed in `totals`.
- `calls`, `input`, `output` and `cost` come from the LLM usage statistics of the `Chat/listen` feature in this guild (the same figures as in [`/guilds/{gid}/llm-usage`](#get-apiguildsgidllm-usage), all models together): API calls, uncached input tokens and output tokens (thinking included), and the estimated cost in USD. Cache reads and writes are priced into `cost` but not listed. A run that failed before the API answered may count a call without tokens.
- `per_day` is oldest first and lists every day in the window that has runs or usage.
- `cost` is `null` where it can't be priced: a day with tokens of a model without a price, every total that includes such a day, or everywhere while the bot's LLM helper predates this report (it is loaded at bot start, so until the next restart; the token counts are then `0` too). `cost_per_kept_note` is `cost / notes_kept` when both are above 0, else `null`.
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

### GET `/api/guilds/{gid}/memory/tidy`

**Tier: manager.** Query `requested_by`. Suggestions for tidying up the guild's notes, and how the last review went:

```json
{
  "state": "idle",
  "available": true,
  "model": "claude-fable-5-2",
  "effort": "medium",
  "reviewed_at": "2026-12-07T14:03:00.120000+00:00",
  "outcome": "ok",
  "reviewed_notes": 42,
  "retry_after": 0,
  "suggestions": [
    {
      "key": "3f9c0a1b2c3d4e5f",
      "kind": "rewrite",
      "source": "review",
      "rule": null,
      "about": "123456789012345678",
      "notes": [
        {"id": 12, "text": "Favourite is Kronii.", "source": "auto"},
        {"id": 31, "text": "Favourite VTuber is Ina.", "source": "listen"}
      ],
      "keep": null,
      "text": "Favourite VTuber is Ina (used to be Kronii).",
      "reason": "Two notes name different favourites; the newer one is the current state."
    }
  ]
}
```

- `state`: `running` while a review is going on in the guild (from the moment the `POST` below has answered `202`), else `idle`. `available` is `false` when the bot has no API key, so a review can't be started. `model` and `effort` are what a review runs on.
- `reviewed_at` (ISO 8601, UTC) is when the last review ended, `outcome` is `ok` or `failed` (the request didn't go through or the answer was unusable; it then left no suggestions), `reviewed_notes` how many notes it read. All three are `null` if there never was one. The last review is stored with the notes, so it survives restarts.
- `retry_after`: seconds until a review may be started again, `0` if it may now (the other refusals of the `POST` aren't reflected here).
- `suggestions` lists the rule suggestions first, then those of the last review. Rules are computed on every request and cost nothing: `duplicate` (notes about the same subject that say the same apart from case, spacing and the punctuation they end with (`.`, `!`, `?`, `…`); `keep` is the one that stays, the newest, a mod's note counting like any other) and `left` (every note about a member who is no longer on the server; only reported once the bot's member cache of the guild is complete). Rule suggestions are always `delete` with `text` and `reason` `null`. A review suggestion has `rule` and `keep` `null` and always a `reason`.
- `kind`: `rewrite` turns all `notes` into one note with `text`; the oldest keeps its number, the others are deleted. A single note may be rewritten too. `delete` deletes all `notes`.
- `about` is the user id (a string) all notes of the suggestion are about, `null` for the server. `notes` is oldest first, each `{"id", "text", "source"}`; `keep` has the same shape.
- `key` is 16 hex characters, computed over what the suggestion does and the current id, subject and text of every note it names. It is stable while those notes are unchanged; once one of them changes or is deleted (or, for a rewrite, another note about the same subject comes to say its text) the suggestion is stale and no longer listed (a rule suggestion may reappear under a new key). Dismissed suggestions are never listed.
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

### POST `/api/guilds/{gid}/memory/tidy`

**Tier: manager.** Body `{"requested_by": "<uid>"}`. Starts a review of all of the guild's notes by Claude and answers `202 {"state": "running"}` at once; the review takes up to about 3 minutes, so poll the `GET` above until `state` is `idle`. It sends every note of the guild (with its number, date and whether a mod wrote it, and the members' current display names) and nothing else; when they don't all fit under the size ceiling it sends the oldest ones that do (`reach.review_reads` in [`GET /memory`](#get-apiguildsgidmemory), and `reviewed_notes` above afterwards). For a contradiction it is told that a newer note beats an older one and otherwise to judge by content; a mod's note counts like any other. Its suggestions are checked by the bot before they are stored: notes that exist, all about one subject, each note in at most one suggestion, at most 8 notes and at most 12 suggestions, a rewrite text that is not empty, changes something and doesn't repeat another note. A note changed while the review ran drops the suggestions that name it. If the `chat` cog is reloaded while a review runs, its result is discarded and the last review stays as it was. Memory being off doesn't prevent a review.

- `409 {"error": "unavailable"}`: the bot has no API key.
- `409 {"error": "empty"}`: the guild has no notes.
- `409 {"error": "busy"}`: a review is going on in this guild.
- `409 {"error": "early", "retry_after": <int>}`: at most one review per guild an hour after one that worked, 5 minutes after one that failed, counted from when it ended; `retry_after` is the seconds left.
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

The bot logs `notes review started by mod <requested_by> in guild <gid> (web)` and how many notes it read and suggestions it kept, never note text. The review shows up as `Chat/tidy` in [`/guilds/{gid}/llm-usage`](#get-apiguildsgidllm-usage).

### POST `/api/guilds/{gid}/memory/tidy/{key}`

**Tier: manager.** Body `{"requested_by": "<uid>", "action": "apply" | "dismiss"}`. Nothing is ever applied without this call, one suggestion at a time.

- `apply` → `200 {"ok": true, "action": "apply", "deleted": [31], "note": <note object>}`: `deleted` are the ids removed, `note` is the note that remains after a `rewrite` (the object of [`GET /memory`](#get-apiguildsgidmemory)), `null` after a `delete`. The remaining note keeps its number and `ts`. If every note of the suggestion was one Kurisu may replace herself (any note about a member, a mod's included), it keeps its `source`, `by` and `channel`, so she can still correct it when the member contradicts it later; otherwise (server notes) it becomes `source: "mod"` with `by` = the requester, keeping the `channel` of an overheard note, like an edit. Either way its `mod` is set to the requester and the time of applying.
- `dismiss` → `200 {"ok": true, "action": "dismiss"}`: the suggestion is no longer listed until a note it names changes. Dismissing it again is fine. The bot keeps the last 200 dismissed keys per guild.
- `400 {"error": "bad action"}` if `action` is anything else (checked after `requested_by`).
- `404 {"error": "unknown suggestion"}` if `{key}` is no current suggestion. For `dismiss` this includes a review suggestion that went stale.
- `409 {"error": "stale"}` (`apply` only): a review suggestion whose notes changed or are gone since, or a rewrite whose text another note about the same subject says by now. A rule suggestion whose notes changed has a new key, so its old key is `404`.
- `503 {"error": "chat unavailable"}` also if the running `chat` cog predates this endpoint.

### POST `/api/guilds/{gid}/memory/notes`

**Tier: manager.** Body `{"requested_by": "<uid>", "text": "…", "about": "<uid>" | null}`. `about` is a user id, not checked for membership (omit or `null` for the server). The text is cleaned like every note (one line, mentions and tags defused) and cut to `note_limit` characters.

- `201` with the stored note object; its `mod` is the requester.
- `400 {"error": "invalid text"}` / `{"error": "empty text"}` / `{"error": "invalid about"}`, `409 {"error": "duplicate"}` if the same text about the same subject exists.

### PATCH `/api/guilds/{gid}/memory/notes/{nid}`

**Tier: manager.** Body `{"requested_by": "<uid>", "text": "…"}` → the note object; it now has `source: "mod"`, `by` = the requester and `mod` = the requester and the time of the edit, and keeps the `channel` of an overheard note. `404 {"error": "unknown note"}`, `400` for a non-integer `{nid}` (`invalid note id`) or an unusable text.

### DELETE `/api/guilds/{gid}/memory/notes/{nid}`

**Tier: manager.** Query `requested_by`. → `{"deleted": 1}`, or `404 {"error": "unknown note"}`. Note ids are never reused.

### DELETE `/api/guilds/{gid}/memory/notes`

**Tier: manager.** Bulk delete, query `requested_by` plus exactly one of `about=<uid>` (every note about that user, also one who left) or `all=confirm` (every note of the guild). → `{"deleted": <count>}`. `400` if neither or both are given, or `all` isn't the literal `confirm`.

Every memory change is logged by the bot with the guild and `requested_by`, plus the note id (add, edit, delete), the number of notes removed (bulk delete), the new state (on/off), the channel id and whether it was excluded or included, or the suggestion key with the ids kept and deleted (marked `web` in the log line), never the note text.

## Data notes

- Statistics come from the bot's `stats.db` (populated by the `stats` cog's live listeners and optional `stats backfill`). They only cover activity since collection began (or as far back as a backfill ran) — not the guild's full Discord history.
- The API reads the database via its own read-only connection concurrently with the stats writer (WAL), so values can trail live Discord activity by up to one flush interval.
- If a query fails or the database doesn't exist yet, affected statistics come back as zeros / `null` / empty lists rather than an error.

## Configuration reference (server operator)

Set in the bot's `.env`:

| Variable | Default | Meaning |
|---|---|---|
| `WEBAPI_KEY` | *(unset — API disabled)* | Comma-separated set of accepted API keys |
| `WEBAPI_HOST` | `127.0.0.1` | Bind address |
| `WEBAPI_PORT` | `8080` | Bind port |
| `STATS_DB_PATH` | `<repo>/stats.db` | Stats database location (shared with the stats cog) |
