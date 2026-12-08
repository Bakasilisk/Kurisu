"""Run Kurisu's prompt checks (evals/runner.py) from a terminal, by hand.

    python scripts/prompt_eval.py --list            # the cases, no request
    python scripts/prompt_eval.py --dry             # build every request, no request, no key needed
    python scripts/prompt_eval.py [--kind K] [--case ID] [--runs N] [--yes]

A real run sends requests to the Claude API and costs money: without --yes
it says how many requests it will make at most and asks first. One line per
case, then a summary with tokens and the estimated cost; exit code 1 when a
case failed (or the run stopped early), 2 on a usage error. Interrupted
(Ctrl-C, exit code 130) or failed, it still prints what was sent and what
it cost so far.

Safe next to the running bot: it never starts the bot, never reads or writes
chat_memory.json and stores no note. The API key is taken as bot.py takes
it: a line in .env (in the repo root here; bot.py reads .env from where it
is started) wins over an exported ANTHROPIC_API_KEY. Read only for a real
run, which says which of the two it used. The bot keeps the usage statistics (llm_stats.json) in memory and
rewrites the whole file on every request, so a second process writing it
would lose either its own counts or the bot's: this script points the
statistics and the quota file into a temporary folder, deletes it at the
end, and prints its tokens and cost instead. Its requests therefore do not
appear on the usage page; a run from the dashboard (POST /api/evals) does.
Never run by tests/run.py.
"""

import argparse
import asyncio
import os
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_env_key(path: str) -> str | None:
    """ANTHROPIC_API_KEY from an .env file, parsed the way bot.py parses it
    (KEY=value lines, # comments, the last one wins), or None when the file
    or the line is missing. An empty value is "" (bot.py sets that too)."""
    if not os.path.exists(path):
        return None
    key = None
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                try:
                    name, val = line.split("=", 1)
                except ValueError:
                    continue
                if name.strip() == "ANTHROPIC_API_KEY":
                    key = val.strip()
    return key


def load_key(path: str) -> str | None:
    """Put the API key into the environment the way bot.py does: a line in
    .env is written into the environment whatever was there, so .env wins
    over an exported ANTHROPIC_API_KEY (and an empty line there clears it).
    Returns where the key now comes from, ".env" or "the environment", or
    None without one. Never the key itself."""
    key = read_env_key(path)
    if key is not None:
        os.environ["ANTHROPIC_API_KEY"] = key
        return ".env" if key else None
    return "the environment" if os.environ.get("ANTHROPIC_API_KEY") else None


def _cost_text(cost) -> str:
    return "unknown (a model without a price)" if cost is None else f"${cost:.4f}"


def _parser():
    p = argparse.ArgumentParser(description="Kurisu's prompt checks against the real model (costs money).")
    p.add_argument("--list", action="store_true", help="list the cases, send nothing")
    p.add_argument("--dry", action="store_true", help="build every request and check the cases, send nothing")
    p.add_argument("--kind", action="append", choices=("reply", "listen", "tidy", "names"), help="only this kind (repeatable)")
    p.add_argument("--case", action="append", metavar="ID", help="only this case (repeatable)")
    p.add_argument("--runs", type=int, default=3, help="runs per case (default 3)")
    p.add_argument("--yes", action="store_true", help="don't ask before sending")
    return p


def main(argv=None, *, ask=None, env_file=None, confirm=None, out=None) -> int:
    """The script; `ask`, `env_file`, `confirm` (a function returning the
    answer to the question) and `out` let the offline checks run it without
    a key, a terminal or a request."""
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    if args.runs < 1:
        print("--runs must be at least 1", file=out)
        return 2
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from evals import runner

    try:
        cases = runner.load_cases()
    except Exception as e:
        print(f"The cases can't be used: {' '.join(str(e).split()) or type(e).__name__}", file=out)
        return 2
    if args.case:
        unknown = sorted(set(args.case) - {c["id"] for c in cases})
        if unknown:
            print(f"Unknown case(s): {', '.join(unknown)}", file=out)
            return 2
        cases = [c for c in cases if c["id"] in args.case]
    cases = runner.select(cases, args.kind)
    if not cases:
        print("No case matches.", file=out)
        return 2

    if args.list:
        for c in cases:
            print(f"{c['kind']:<7} {c['id']:<28} {c['title']}", file=out)
        print(f"{len(cases)} cases", file=out)
        return 0

    requests = runner.max_requests(cases, args.runs)
    if args.dry:
        broken = 0
        sizes = {}
        for c in cases:
            try:
                request = runner.build_request(c)
            except Exception as e:
                broken += 1
                print(f"BROKEN  {c['id']}: {e}", file=out)
                continue
            sizes.setdefault(c["kind"], []).append(runner.request_size(request))
        for kind, kind_sizes in sizes.items():
            avg = sum(kind_sizes) // len(kind_sizes)
            print(f"{kind:<7} {len(kind_sizes):>3} cases, about {avg} characters ({avg // 4} tokens) sent per request", file=out)
        print(
            f"{len(cases)} cases built, {broken} broken. A run with --runs {args.runs} sends at most "
            f"{requests} requests; output and thinking tokens are only known afterwards.",
            file=out,
        )
        return 1 if broken else 0

    from cogs import llm

    if ask is None:
        source = load_key(env_file or os.path.join(REPO, ".env"))
        if source is None or not llm.configured():
            print("No ANTHROPIC_API_KEY (environment or .env): nothing sent.", file=out)
            return 2
        print(f"API key: from {source}.", file=out)

    print(
        f"{len(cases)} cases x {args.runs} runs: at most {requests} requests to the Claude API. "
        "Tokens, and so the cost, are only known afterwards.",
        file=out,
    )
    if not args.yes:
        answer = (confirm or (lambda: input("Send them? [y/N] ")))()
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing sent.", file=out)
            return 2

    # The bot's statistics and quota files stay untouched (see the docstring).
    scratch = tempfile.mkdtemp(prefix="kurisu-evals-")
    saved = llm.STATS_FILE, llm.QUOTA_FILE
    llm.STATS_FILE = os.path.join(scratch, "llm_stats.json")
    llm.QUOTA_FILE = os.path.join(scratch, "llm_usage.json")
    llm._stats.clear()
    llm._usage.clear()
    sent = [0]
    before = runner.usage_now()
    try:
        def progress(done, total):
            print(f"\r{done}/{total} case runs", end="", file=sys.stderr, flush=True)

        def on_request(count):
            sent[0] = count

        result = asyncio.run(runner.run(cases, runs=args.runs, ask=ask, progress=progress, on_request=on_request))
        print("", file=sys.stderr)
    except BaseException as e:
        # Ctrl-C or a crash: what was sent is paid for, so say what it cost
        # (before the scratch folder with the statistics goes).
        tokens, cost = runner.spent_since(before)
        why = "Interrupted" if isinstance(e, KeyboardInterrupt) else f"Failed ({type(e).__name__})"
        print(
            f"\n{why} after {sent[0]} requests. Tokens so far: {tokens['input']} in, {tokens['output']} out, "
            f"{tokens['cache_read']} cache read, {tokens['cache_write']} cache write. "
            f"Estimated cost so far: {_cost_text(cost)}. A request still waiting for its answer "
            "may be billed too and is not counted.",
            file=out,
        )
        return 130 if isinstance(e, KeyboardInterrupt) else 1
    finally:
        llm.STATS_FILE, llm.QUOTA_FILE = saved
        shutil.rmtree(scratch, ignore_errors=True)

    for entry in result["cases"]:
        mark = "ok    " if entry["runs"] == args.runs and not entry["failures"] else "FAILED"
        print(f"{entry['passed']}/{entry['runs']} {mark} {entry['kind']:<7} {entry['id']:<28} {entry['title']}", file=out)
        for failure in entry["failures"]:
            print(f"        {failure}", file=out)
    tokens = result["tokens"]
    print(
        f"\n{result['passed']}/{result['total']} cases passed ({args.runs} runs each), {result['requests']} requests. "
        f"Tokens: {tokens['input']} in, {tokens['output']} out, {tokens['cache_read']} cache read, "
        f"{tokens['cache_write']} cache write. Estimated cost: {_cost_text(result['cost'])}.",
        file=out,
    )
    if result["stopped"]:
        print(f"Stopped early: {result['stopped']}.", file=out)
    return 0 if result["passed"] == result["total"] and not result["stopped"] else 1


if __name__ == "__main__":
    sys.exit(main())
