"""Shared Claude API helper — NOT a cog (there is no setup()).

Several cogs import this module for one lazily-built AsyncAnthropic client,
a single `ask()` call wrapper with the repo's standard error mapping, image
preparation for vision requests, and a persistent rolling quota.

It is excluded from cog discovery in both `cogs/management.py`
(`_NON_COG_FILES`) and `cogs/webapi.py` (`_NON_COGS`), so it never shows up as
a phantom `.feature` / `.cog` entry. Like `storage.py`, `.cog reload <x>` does
NOT reload this module — Python keeps the already-imported copy in
sys.modules — so a change here needs a bot restart.
"""

import asyncio
import base64
import io
import json
import logging
import os
import time

import anthropic
import discord
import pydantic
from anthropic import AsyncAnthropic
from PIL import Image, ImageOps

from .storage import data_path, load_json, save_json_atomic

logger = logging.getLogger(__name__)

# Deferred-config convention: module constants, no live config command.
MODEL_SMART = "claude-opus-5-5"
MODEL_FAST = "claude-haiku-5-5"
# The most capable (and slowest, priciest) model; on trial for stats' Wrapped.
MODEL_BEST = "claude-fable-5-2"

# These models run safety classifiers that can decline a harmless request
# (stop_reason "refusal"). With server-side fallbacks the API re-runs a
# declined request on the model Anthropic recommends for that case, inside
# the same call. Haiku has no server-side fallback, so it isn't listed.
_FALLBACK_MODELS = frozenset({MODEL_SMART, MODEL_BEST})
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Flipped off for the rest of the process if the API rejects the fallback
# request shape, so a beta that is unavailable can't take every feature down.
_fallbacks_enabled = True
API_TIMEOUT_SECONDS = 60.0

class LLMUnavailable(Exception):
    """The request could not produce a usable answer. `.reason` is one of
    "not_configured", "auth", "rate_limited", "service", "refusal", "empty",
    "timeout" — callers map it to a user-facing message. Already logged by
    the time it's raised."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason
        # Web searches that had already run when a tools request failed (they
        # are billed either way); set by ask().
        self.web_search_requests = 0


# --- Client ----------------------------------------------------------------------

_client: AsyncAnthropic | None = None


def configured() -> bool:
    """True if ANTHROPIC_API_KEY is set (non-empty). Read at call time — bot.py's
    .env loader has populated os.environ before any cog loads."""
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def get_client() -> AsyncAnthropic:
    """Lazy process-wide singleton. Deliberately never closed: several cogs share
    it, so no single cog's cog_unload may close it."""
    global _client
    if _client is None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise LLMUnavailable("not_configured")
        _client = AsyncAnthropic(api_key=api_key, timeout=API_TIMEOUT_SECONDS, max_retries=1)
    return _client


# Token usage of the most recent successful ask() — for test scripts. Mutated in
# place (never rebound) so `from cogs.llm import last_usage` stays live.
last_usage: dict = {}


_MAX_PAUSE_RESUMES = 3


def _web_search_requests(response) -> int:
    server_tool_use = getattr(response.usage, "server_tool_use", None)
    return getattr(server_tool_use, "web_search_requests", 0) or 0


def _web_sources(response) -> list[str]:
    """URLs the answer's text cites, in order, without duplicates."""
    urls: list[str] = []
    for block in response.content:
        if block.type != "text":
            continue
        for citation in getattr(block, "citations", None) or ():
            url = getattr(citation, "url", None)
            if url and url not in urls:
                urls.append(url)
    return urls


async def ask(
    *,
    model: str,
    system,
    content=None,
    messages=None,
    max_tokens: int = 4000,
    effort: str = "medium",
    schema=None,
    tools=None,
    timeout: float | None = None,
    log_name: str = "LLM",
):
    """One request to Claude. Returns the joined text (schema=None) or the
    parsed pydantic instance (schema=<BaseModel subclass>). Raises LLMUnavailable
    on any failure, after logging it with `log_name` as prefix.

    `system`: str or a list of system content blocks (may carry cache_control).
    `content`: str or a list of user content blocks (text / image) — the usual
    single user turn.
    `messages`: instead of `content`, a ready list of {"role", "content"} turns
    ending with a user turn (a conversation). Exactly one of the two is given.
    `tools`: server-side tool definitions (e.g. web search), text requests only.
    A paused server-tool turn is resumed here, inside the same `timeout`;
    `last_usage` then also reports `web_search_requests` and `web_sources`.
    `timeout`: overall wall-clock cap; None relies on the client's own timeout."""
    searched = [0]
    try:
        return await _ask(
            model=model, system=system, content=content, messages=messages,
            max_tokens=max_tokens, effort=effort, schema=schema, tools=tools,
            timeout=timeout, log_name=log_name, searched=searched,
        )
    except LLMUnavailable as e:
        e.web_search_requests = searched[0]
        raise


async def _ask(*, model, system, content, messages, max_tokens, effort, schema, tools, timeout, log_name, searched):
    """ask()'s body. `searched[0]` carries the running web search count out,
    also when this raises."""
    if (content is None) == (messages is None):
        raise TypeError("ask() takes exactly one of content / messages")
    if tools and schema is not None:
        raise TypeError("ask() does not combine tools with schema")
    if messages is None:
        messages = [{"role": "user", "content": content}]

    try:
        client = get_client()
    except LLMUnavailable:
        logger.warning("%s: ANTHROPIC_API_KEY not configured", log_name)
        raise

    kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        output_config={"effort": effort},
        system=system,
        messages=messages,
    )
    if tools:
        kwargs["tools"] = tools

    async def send():
        """One API request, with server-side fallbacks where the model has
        them. If that request shape is rejected, fallbacks are switched off
        for the process and the request goes out once more without them."""
        global _fallbacks_enabled
        if _fallbacks_enabled and model in _FALLBACK_MODELS:
            extra = dict(betas=[_FALLBACK_BETA], fallbacks="default")
            try:
                if schema is not None:
                    return await client.beta.messages.parse(output_format=schema, **kwargs, **extra)
                return await client.beta.messages.create(**kwargs, **extra)
            except anthropic.BadRequestError:
                logger.warning(
                    "%s: request with server-side fallbacks was rejected; retrying without",
                    log_name, exc_info=True,
                )
            # A 400 can also mean the request itself is bad (it then fails
            # again right here, as it always did). Only when the plain
            # request goes through was the fallback shape the problem.
            response = await plain()
            _fallbacks_enabled = False
            logger.warning("%s: server-side fallbacks are off until restart", log_name)
            return response
        return await plain()

    async def plain():
        if schema is not None:
            return await client.messages.parse(output_format=schema, **kwargs)
        return await client.messages.create(**kwargs)

    async def request():
        response = await send()
        if schema is not None or not tools:
            return response
        # A server-tool turn can come back paused: send it again with the
        # paused response appended, unchanged, and the API resumes it.
        # Each resume is a request of its own, so the searches add up.
        searched[0] += _web_search_requests(response)
        for _ in range(_MAX_PAUSE_RESUMES):
            if response.stop_reason != "pause_turn":
                break
            kwargs["messages"] = [*kwargs["messages"], {"role": "assistant", "content": response.content}]
            response = await send()
            searched[0] += _web_search_requests(response)
        return response

    call = request()

    # Most-specific-first: AuthenticationError/RateLimitError are APIStatusError
    # subclasses, and APITimeoutError is an APIConnectionError subclass.
    try:
        if timeout is None:
            response = await call
        else:
            response = await asyncio.wait_for(call, timeout)
    except asyncio.TimeoutError:
        logger.warning("%s: request exceeded %.0fs wall-clock cap", log_name, timeout, exc_info=True)
        raise LLMUnavailable("timeout") from None
    except anthropic.APITimeoutError:
        logger.warning("%s: Anthropic request timed out", log_name, exc_info=True)
        raise LLMUnavailable("timeout") from None
    except anthropic.AuthenticationError:
        logger.error("%s: Anthropic authentication failed", log_name, exc_info=True)
        raise LLMUnavailable("auth") from None
    except anthropic.RateLimitError:
        logger.warning("%s: Anthropic rate-limited", log_name, exc_info=True)
        raise LLMUnavailable("rate_limited") from None
    except anthropic.APIStatusError:
        logger.error("%s: Anthropic API error", log_name, exc_info=True)
        raise LLMUnavailable("service") from None
    except anthropic.APIConnectionError:
        logger.error("%s: Anthropic connection error", log_name, exc_info=True)
        raise LLMUnavailable("service") from None
    except anthropic.APIError:
        # Anything else the SDK raises (e.g. APIResponseValidationError).
        logger.error("%s: Anthropic SDK error", log_name, exc_info=True)
        raise LLMUnavailable("service") from None
    except (pydantic.ValidationError, json.JSONDecodeError):
        # messages.parse validates inside the SDK call, so malformed or
        # truncated JSON surfaces here — including a refusal/max_tokens stop
        # whose partial text isn't valid JSON (indistinguishable from outside).
        logger.error("%s: structured output failed to validate", log_name, exc_info=True)
        raise LLMUnavailable("empty") from None

    stop_reason = response.stop_reason
    if stop_reason == "pause_turn":
        logger.error("%s: turn still paused after %d resumes", log_name, _MAX_PAUSE_RESUMES)
        raise LLMUnavailable("empty")
    if stop_reason == "refusal":
        logger.warning("%s: model refused (model=%s)", log_name, model)
        raise LLMUnavailable("refusal")
    if schema is not None and stop_reason == "max_tokens":
        logger.error("%s: structured output truncated at max_tokens=%d", log_name, max_tokens)
        raise LLMUnavailable("empty")

    if schema is None:
        # content[0] can be a thinking block, so join every text block.
        result = "".join(block.text for block in response.content if block.type == "text")
        if not result.strip():
            logger.error("%s: empty response (stop_reason=%s)", log_name, stop_reason)
            raise LLMUnavailable("empty")
    else:
        result = response.parsed_output
        if result is None:
            logger.error("%s: no parsed output (stop_reason=%s)", log_name, stop_reason)
            raise LLMUnavailable("empty")

    usage = response.usage
    served_by = getattr(response, "model", None) or model
    if served_by != model:
        logger.warning("%s: %s declined, answered by fallback model %s", log_name, model, served_by)
    last_usage.clear()
    last_usage.update(
        model=model,
        served_by=served_by,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens or 0,
        cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
    )
    if tools:
        last_usage.update(web_search_requests=searched[0], web_sources=_web_sources(response))
    # input_tokens excludes what was read from or written to the prompt cache.
    logger.info(
        "%s: model=%s input_tokens=%d output_tokens=%d cache_read=%d cache_write=%d",
        log_name, served_by, usage.input_tokens, usage.output_tokens,
        last_usage["cache_read_input_tokens"], last_usage["cache_creation_input_tokens"],
    )
    return result


# --- Channels --------------------------------------------------------------------

def channel_is_nsfw(channel) -> bool:
    """Age-restricted check that fails closed. A thread has no NSFW flag of its
    own (it inherits the parent's), and discord.py's Thread.is_nsfw() returns
    False when the parent isn't cached — treat an unresolvable parent, or a
    channel type with no is_nsfw at all (e.g. the PartialMessageable a slash
    command gets for an uncached channel), as age-restricted. Callers decide
    what that costs: summary/catchup skip images, chat refuses outright."""
    if isinstance(channel, discord.Thread) or getattr(channel, "parent_id", None) is not None:
        channel = getattr(channel, "parent", None)
        if channel is None:
            return True
    is_nsfw = getattr(channel, "is_nsfw", None)
    if not callable(is_nsfw):
        return True
    return bool(is_nsfw())


# --- Images ----------------------------------------------------------------------
# The host has little free RAM: everything is gated on attachment metadata before
# download, decoded one image at a time, and shrunk before any full-size convert.

IMAGE_MAX_BYTES = 8 * 1024 * 1024
IMAGE_MAX_PIXELS = 40_000_000
# Non-JPEG formats decode at full size (no draft mode): a 12 MP RGBA PNG peaks
# above 100 MB while shrinking, on a host with ~270 MB free. JPEG stays cheap.
IMAGE_MAX_PIXELS_NON_JPEG = 8_000_000
IMAGE_MAX_SIDE = 1280
_JPEG_QUALITY = 85

_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")

# Serializes download+decode across every cog using this module, so at most one
# image is in memory being processed at a time.
_image_lock = asyncio.Lock()


def _pixel_cap(is_jpeg: bool) -> int:
    return IMAGE_MAX_PIXELS if is_jpeg else IMAGE_MAX_PIXELS_NON_JPEG


def looks_like_image(filename: str, content_type: str | None) -> bool:
    if content_type and content_type.startswith("image/"):
        return True
    return (filename or "").lower().endswith(_IMAGE_EXTENSIONS)


def attachment_image_ok(attachment) -> bool:
    """Decidable from metadata alone (no download): an image, small enough on disk,
    and — when Discord reports dimensions — not over the pixel cap for its format."""
    if not looks_like_image(attachment.filename, attachment.content_type):
        return False
    if attachment.size > IMAGE_MAX_BYTES:
        return False
    width, height = attachment.width, attachment.height
    is_jpeg = (attachment.content_type or "").startswith("image/jpeg") or (
        attachment.filename or ""
    ).lower().endswith((".jpg", ".jpeg"))
    if width and height and width * height > _pixel_cap(is_jpeg):
        return False
    return True


def downscale_image(data: bytes) -> bytes:
    """Decode, take the first frame, shrink so the longest side <= IMAGE_MAX_SIDE
    (never upscale), flatten alpha onto white, return JPEG bytes. Raises
    ValueError for undecodable data or more pixels than the format's cap.
    Synchronous — run it via asyncio.to_thread."""
    try:
        img = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as e:
        raise ValueError(f"image too large: {e}") from None
    except Exception as e:
        raise ValueError(f"undecodable image: {e}") from None

    try:
        # img.size is known from the header — check before any pixel data loads.
        # PIL's own DecompressionBombWarning threshold (~89M px) is above this
        # cap, so anything that would trigger the warning is rejected here.
        width, height = img.size
        if width * height > _pixel_cap(img.format == "JPEG"):
            raise ValueError(f"image too large: {width}x{height}")
        try:
            img.seek(0)  # first frame of an animation
            # Shrink first (JPEG draft-mode decoding for free) so the convert
            # steps below run at the small size. PIL resizes "1"/"P" images
            # with nearest-neighbour only, so those get a cheap nearest pass
            # to 2x the target, then a convert, then the real filtered pass.
            if img.mode in ("1", "P"):
                img.thumbnail((IMAGE_MAX_SIDE * 2, IMAGE_MAX_SIDE * 2))
                img = img.convert("RGBA" if "transparency" in img.info else "RGB")
            img.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
            img = ImageOps.exif_transpose(img)  # phone photos would arrive sideways otherwise

            if img.mode in ("RGBA", "LA", "PA"):
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                img = flat
            elif img.mode != "RGB":
                img = img.convert("RGB")

            out = io.BytesIO()
            img.save(out, format="JPEG", quality=_JPEG_QUALITY)
            return out.getvalue()
        except ValueError:
            raise
        except Image.DecompressionBombError as e:
            raise ValueError(f"image too large: {e}") from None
        except Exception as e:
            raise ValueError(f"undecodable image: {e}") from None
    finally:
        img.close()


async def image_block_from_attachment(attachment) -> dict | None:
    """A base64 image content block for a discord.Attachment, or None on any
    failure (rejected by the metadata gate, download error, decode error).
    Logs a warning on failure; never raises."""
    name = getattr(attachment, "filename", "?")
    try:
        if not attachment_image_ok(attachment):
            logger.warning("LLM: attachment %s rejected (not an image or over size/pixel limits)", name)
            return None
        async with _image_lock:
            data = await attachment.read()
            jpeg = await asyncio.to_thread(downscale_image, data)
            del data
    except Exception:
        logger.warning("LLM: could not prepare image attachment %s", name, exc_info=True)
        return None
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/jpeg",
            "data": base64.b64encode(jpeg).decode("ascii"),
        },
    }


def image_block_from_url(url: str) -> dict:
    return {"type": "image", "source": {"type": "url", "url": url}}


# --- Persistent rolling quota ----------------------------------------------------
# One file for every feature: {"<feature>": {"<scope>": [["<user_id>", epoch], ...]}}.
# Loaded once at import into a module-level dict shared by every RollingQuota.
# Wall-clock time.time() since it's persisted across restarts. Scope is always
# stringified (a guild id or "global").

QUOTA_FILE = data_path("llm_usage.json")
_PRUNE_AFTER_SECONDS = 24 * 60 * 60


def _load_usage() -> dict:
    data = load_json(QUOTA_FILE)
    return data if isinstance(data, dict) else {}


_usage: dict = _load_usage()


def _save_usage() -> None:
    # Reads QUOTA_FILE at call time so a test can repoint it.
    save_json_atomic(QUOTA_FILE, _usage)


class RollingQuota:
    def __init__(self, feature: str):
        self.feature = feature

    def _entries(self, scope) -> list:
        return _usage.get(self.feature, {}).get(str(scope), [])

    def _timestamps(self, scope, window_seconds: float, user_id, now: float) -> list:
        """Timestamps of the runs inside the window. With user_id, only that user's."""
        uid = None if user_id is None else str(user_id)
        return [
            ts for entry_uid, ts in self._entries(scope)
            if ts > now - window_seconds and (uid is None or entry_uid == uid)
        ]

    def count(self, scope, *, window_seconds: float, user_id=None, now: float | None = None) -> int:
        """Runs counted in (feature, scope) inside the window — e.g. for an "N/5" footer.
        With user_id, only that user's entries count."""
        if now is None:
            now = time.time()
        return len(self._timestamps(scope, window_seconds, user_id, now))

    def retry_after(
        self, scope, *, window_seconds: float, limit: int, user_id=None, now: float | None = None
    ) -> float:
        """Seconds until another run is allowed in (feature, scope), 0 if allowed now.
        With user_id, only that user's entries count."""
        if now is None:
            now = time.time()
        counted = self._timestamps(scope, window_seconds, user_id, now)
        if len(counted) < limit:
            return 0
        # min(), not counted[0]: robust to a clock step / out-of-order entries.
        return max(0, min(counted) + window_seconds - now)

    def record(self, scope, user_id, now: float | None = None) -> list:
        """Count one run. Prunes entries older than 24h and saves atomically.
        Returns the stored entry, to pass to refund()."""
        if now is None:
            now = time.time()
        entries = _usage.setdefault(self.feature, {}).setdefault(str(scope), [])
        entries[:] = [e for e in entries if e[1] >= now - _PRUNE_AFTER_SECONDS]
        entry = [str(user_id), now]
        entries.append(entry)
        _save_usage()
        return entry

    def adopt(self, scopes: dict, now: float | None = None) -> bool:
        """One-time import of state another file used to hold, in this feature's
        shape ({"<scope>": [["<user_id>", epoch], ...]}). Does nothing once the
        feature has any state of its own; takes only well-formed entries from
        the last 24h. True if something was imported."""
        if now is None:
            now = time.time()
        if _usage.get(self.feature):
            return False
        adopted = {}
        for scope, entries in scopes.items():
            if not isinstance(entries, list):
                continue
            kept = [
                [str(e[0]), e[1]] for e in entries
                if isinstance(e, (list, tuple)) and len(e) == 2
                and isinstance(e[1], (int, float)) and not isinstance(e[1], bool)
                and now - _PRUNE_AFTER_SECONDS <= e[1] <= now
            ]
            if kept:
                adopted[str(scope)] = kept
        if not adopted:
            return False
        _usage[self.feature] = adopted
        _save_usage()
        return True

    def refund(self, scope, entry) -> None:
        """Remove `entry` (from record()) if it's still present — e.g. the API call
        failed, so the run shouldn't cost quota."""
        entries = _usage.get(self.feature, {}).get(str(scope))
        if entries and entry in entries:
            entries.remove(entry)
            _save_usage()
