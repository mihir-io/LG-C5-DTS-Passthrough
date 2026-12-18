"""Build a one-shot Python stream on the PC. No SSH or automatic execution."""
from pathlib import Path
import sys


def bundle(mode="preview"):
    root = Path(__file__).resolve().parent
    names = ["pcm_observe.py", "pcm_window.py"]
    if mode == "preview":
        action = "dry_sequence()"
    elif mode == "pulse":
        names.append("pcm_trial.py")
        action = "authorized_pcm(sys.argv[1:])"
    elif mode == "idle":
        names.append("pcm_idle.py")
        action = "idle_timing()"
    else:
        raise ValueError("expected preview, idle or pulse")
    code = "\n".join((root / n).read_text(encoding="ascii") for n in names)
    code += "\nimport sys\nresult = " + action + "\nprint(json.dumps(result))\n"
    if mode == "pulse":
        code += 'sys.exit(0 if result["outcome"] == "software pulse verified" else 1)\n'
    if mode != "pulse" and ("cset" in code or "mixer_request" in code):
        raise ValueError("unexpected setter in read-only stream")
    compile(code, "<pcm-"+mode+">", "exec")
    return code


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("expected one mode")
    sys.stdout.write(bundle(*sys.argv[1:]))
