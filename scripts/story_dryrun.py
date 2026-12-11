"""Play a whole season of the story game (cogs/story.py) against the real
model, by hand, before the first real season runs on a server.

    python scripts/story_dryrun.py [--rounds N] [--seed S] [--tone TEXT] [--out FILE] [--yes]

It asks for a bible, then for every chapter of a season with an invented
cast, votes at random (seeded, sometimes nobody votes) and writes the bible
and all chapters to FILE (default story_dryrun.md), to read for drift, the
arc and the German. No member's notes, messages or stats go in, and no
proposals are made.

A run sends requests to the Claude API and costs money (a season of 8
rounds: about 3 to 4 USD): without --yes it says how many requests it will
make at most and asks first. Interrupted or failed, it still writes what it
has and prints what it cost so far.

Safe next to the running bot: it never starts the bot and reads or writes
neither story.json nor Discord. The API key is taken as bot.py takes it
(scripts/prompt_eval.py's load_key), and the usage statistics and the quota
file are pointed into a temporary folder, as that script does, so the
requests do not appear on the usage page. Never run by tests/run.py.
"""

import argparse
import asyncio
import importlib.util
import os
import random
import shutil
import sys
import tempfile
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

# Invented names: no member of any server.
CAST = ("Mirelle", "Tobin", "Lenz", "Aylis", "Jorun", "Kessa", "Brann", "Ysolde")
VOTERS = 12


def _prompt_eval():
    spec = importlib.util.spec_from_file_location("prompt_eval", os.path.join(HERE, "prompt_eval.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _parser():
    p = argparse.ArgumentParser(description="A whole season of the story game against the real model (costs money).")
    p.add_argument("--rounds", type=int, default=None, help="rounds with a vote (default: the game's)")
    p.add_argument("--seed", type=int, default=1, help="seed of the random votes (default 1)")
    p.add_argument("--tone", default=None, help="a tone for this season, as a mod would give it")
    p.add_argument("--out", default="story_dryrun.md", help="the file the season is written to")
    p.add_argument("--yes", action="store_true", help="don't ask before sending")
    return p


class _Meter:
    """Wraps the request function and adds up what the answers cost."""

    def __init__(self, llm, ask):
        self.llm, self.ask = llm, ask
        self.requests = 0
        self.models: dict = {}

    async def __call__(self, **kw):
        self.requests += 1
        result = await self.ask(**kw)
        usage = self.llm.last_usage
        counters = self.models.setdefault(usage.get("served_by") or kw["model"], dict.fromkeys(
            ("input", "output", "cache_read", "cache_write", "searches"), 0))
        counters["input"] += usage.get("input_tokens", 0)
        counters["output"] += usage.get("output_tokens", 0)
        counters["cache_read"] += usage.get("cache_read_input_tokens", 0)
        counters["cache_write"] += usage.get("cache_creation_input_tokens", 0)
        return result

    def summary(self) -> str:
        tokens_in = sum(c["input"] + c["cache_read"] + c["cache_write"] for c in self.models.values())
        tokens_out = sum(c["output"] for c in self.models.values())
        costs = [self.llm._cost(model, counters) for model, counters in self.models.items()]
        cost = None if None in costs else sum(costs)
        return (
            f"{self.requests} requests, {tokens_in} tokens in, {tokens_out} out. Estimated cost: {_prompt_eval()._cost_text(cost)}. "
            "A request that failed or was still waiting for its answer may be billed too and is not counted."
        )


async def play(story, args, ask, doc: list) -> str | None:
    """Plays the season into `doc` (lines of Markdown). None when it reached
    its ending, else why it stopped."""
    rng = random.Random(args.seed)
    persona = story.load_persona()
    guild_data = story.guild_story({}, 0)
    season = story.new_season(guild_data, rounds=args.rounds, tone=args.tone)

    bible, reason = await story.write_bible(season, persona=persona, scope=None, ask=ask)
    if bible is None:
        return f"the bible was refused twice ({reason})"
    story.set_bible(season, bible)
    season["status"] = "running"
    for uid, name in enumerate(CAST, 1):
        story.add_cast(season, uid, name, 1)
    doc += [
        f"# Story dry run ({season['rounds_total']} rounds, seed {args.seed})", "",
        f"Persona file: {'used' if persona else 'not found, narrated by the rules alone'}.", "",
        "## Bible", "", f"**Premise:** {bible['premise']}", "", "**Turning points:**",
        *[f"{i}. {beat}" for i, beat in enumerate(bible["beats"], 1)], "",
        f"**Ending:** {bible['ending']}", "", f"**Tone:** {bible['tone']}", "",
        "**Cast:** " + ", ".join(f"{entry['name']} ({entry['role']})" for entry in season["cast"].values()), "",
    ]

    noon = datetime(2027, 1, 4, 12, 0, tzinfo=story.STORY_TZ)
    while True:
        accepted, reason, served_by = await story.write_chapter(season, None, persona=persona, scope=None, ask=ask)
        if accepted is None:
            return f"the chapter of round {story.next_round(season)} was refused twice ({reason})"
        story.keep_draft(guild_data, accepted, served_by=served_by)
        node = story.post_draft(guild_data, noon.timestamp())
        words = len(node["chapter"].split())
        if not node["options"]:
            doc += [f"## Ending ({words} words, {served_by})", "", node["chapter"], ""]
            story.finish_season(guild_data, noon.timestamp())
            return None
        doc += [f"## Round {node['round']} ({words} words, {served_by})", "", node["chapter"], ""]
        doc += [f"- **{o['key']}: {o['title']}** ({o['risk']}): {o['text']}" for o in node["options"]]
        keys = [o["key"] for o in node["options"]]
        for uid in rng.sample(range(1, VOTERS + 1), rng.randint(0, 8)):
            story.cast_vote(node, uid, rng.choice(keys), noon.timestamp() + 3600)
        counts = story.tally(node)
        story.close_round(node, node["closes_at"])
        if story.choose_round(season, node["id"]):
            story.resume(season, node["closes_at"])
        story.resolve_round(node)
        state = node["state"]
        doc += [
            "", f"Votes: {', '.join(f'{k} {counts.get(k, 0)}' for k in keys)}. Chosen: **{node['chosen']}** ({node['chosen_by']}).",
            f"State: tension {state['tension']}; items {state['items']}; characters {state['characters']}; threads {state['flags']}", "",
        ]
        noon += timedelta(days=1)


def main(argv=None, *, ask=None, env_file=None, confirm=None, out=None) -> int:
    """The script; `ask`, `env_file`, `confirm` (a function returning the
    answer to the question) and `out` let the offline checks run it without
    a key, a terminal or a request."""
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from cogs import llm, story

    if args.rounds is not None and not story.ROUNDS_MIN <= args.rounds <= story.ROUNDS_MAX:
        print(f"--rounds must be between {story.ROUNDS_MIN} and {story.ROUNDS_MAX}", file=out)
        return 2
    rounds = args.rounds = args.rounds or story.ROUNDS_DEFAULT

    if ask is None:
        source = _prompt_eval().load_key(env_file or os.path.join(REPO, ".env"))
        if source is None or not llm.configured():
            print("No ANTHROPIC_API_KEY (environment or .env): nothing sent.", file=out)
            return 2
        print(f"API key: from {source}.", file=out)

    # A bible, a chapter per round and the ending; each may be asked for again.
    requests = (rounds + 2) * story.GEN_ATTEMPTS
    print(
        f"A season of {rounds} rounds: between {rounds + 2} and {requests} requests to the Claude API "
        f"({story.STORY_MODEL}). Tokens, and so the cost, are only known afterwards.",
        file=out,
    )
    if not args.yes:
        answer = (confirm or (lambda: input("Send them? [y/N] ")))()
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing sent.", file=out)
            return 2

    # The bot's statistics and quota files stay untouched (see the docstring).
    scratch = tempfile.mkdtemp(prefix="kurisu-story-")
    saved = llm.STATS_FILE, llm.QUOTA_FILE
    llm.STATS_FILE = os.path.join(scratch, "llm_stats.json")
    llm.QUOTA_FILE = os.path.join(scratch, "llm_usage.json")
    llm._stats.clear()
    llm._usage.clear()
    meter = _Meter(llm, ask or llm.ask)
    doc: list = []
    try:
        stopped = asyncio.run(play(story, args, meter, doc))
    except KeyboardInterrupt:
        stopped = "interrupted"
    except llm.LLMUnavailable as e:
        stopped = f"a request failed ({e.reason})"
    except Exception as e:
        # What was sent is paid for: the chapters so far are still written.
        stopped = f"an error ({type(e).__name__}: {e})"
    finally:
        llm.STATS_FILE, llm.QUOTA_FILE = saved
        shutil.rmtree(scratch, ignore_errors=True)

    if stopped:
        doc += ["", f"**Stopped early: {stopped}.**"]
    if doc:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n".join(doc) + "\n")
        print(f"Written to {args.out}.", file=out)
    print(meter.summary(), file=out)
    if stopped:
        print(f"Stopped early: {stopped}.", file=out)
    return 130 if stopped == "interrupted" else 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
