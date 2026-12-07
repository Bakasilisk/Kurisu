"""Run every offline check: `python tests/run.py [name ...]`.

Use the interpreter that has the bot's packages (discord.py, aiohttp):
`.venv/bin/python tests/run.py`, or, where the venv's packages were built
for another Python than its interpreter,
`PYTHONPATH=.venv/lib/python3.13/site-packages python3 tests/run.py`.

Nothing here starts the bot, talks to Discord or calls the Claude API; data
files are redirected to a temp folder (see _setup.py). A check passes if it
exits 0 and prints no line starting with "FAIL". The checks log tracebacks
from fakes that fail on purpose; those are shown only when a check fails."""
import glob, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main(wanted):
    scripts = sorted(glob.glob(os.path.join(HERE, "check_*.py")))
    if wanted:
        scripts = [s for s in scripts if any(w in os.path.basename(s) for w in wanted)]
    if not scripts:
        print("no check matches", wanted)
        return 2
    failed = []
    for script in scripts:
        name = os.path.basename(script)
        try:
            run = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=300, cwd=os.path.dirname(HERE))
            code, out, err = run.returncode, run.stdout, run.stderr
        except subprocess.TimeoutExpired:
            code, out, err = 1, "", "timed out after 300 s"
        lines = out.strip().splitlines()
        bad = [line for line in lines if line.startswith("FAIL")]
        if code != 0 or bad:
            failed.append(name)
            print(f"FAILED  {name}")
            for line in bad or lines[-5:]:
                print("    " + line[:400])
            if not bad:
                print("    " + "\n    ".join(err.strip().splitlines()[-15:]))
        else:
            print(f"ok      {name}: {lines[-1] if lines else ''}")
    print(f"\n{len(scripts) - len(failed)}/{len(scripts)} checks passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
