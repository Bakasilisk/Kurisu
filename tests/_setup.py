"""Shared setup for the offline checks: `from _setup import *`.

Puts the repo on the import path, replaces the packages the checks never
call for real (anthropic, pydantic, PIL) with stand-ins, and gives each
script a throwaway folder (TMP) for the data files it repoints, so no check
touches the bot's real JSON files, Discord or the Claude API."""
import asyncio, sys, types, os, time, inspect, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
TMP = tempfile.mkdtemp(prefix="kurisu-check-")

# Stand-ins: the cogs only need these names to exist; every model answer in
# the checks is a fake.
a = types.ModuleType("anthropic")
for n in ["APITimeoutError","AuthenticationError","RateLimitError","APIStatusError","APIConnectionError","APIError"]:
    setattr(a, n, type(n, (Exception,), {}))
a.BadRequestError = type("BadRequestError", (a.APIStatusError,), {})
class AsyncAnthropic:
    def __init__(self, **k): pass
a.AsyncAnthropic = AsyncAnthropic
sys.modules["anthropic"] = a
p = types.ModuleType("pydantic"); p.ValidationError = type("ValidationError",(Exception,),{}); p.BaseModel = object
sys.modules["pydantic"] = p
pil = types.ModuleType("PIL"); img = types.ModuleType("PIL.Image"); ops = types.ModuleType("PIL.ImageOps")
img.DecompressionBombError = Exception
pil.Image = img; pil.ImageOps = ops
sys.modules.update({"PIL": pil, "PIL.Image": img, "PIL.ImageOps": ops})
