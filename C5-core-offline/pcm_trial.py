"""Future authorized idle PCM rehearsal. Importing this module does nothing.

This is the only file in the rehearsal with a mixer write. Never include it
in read-only SSH checks. The receiver must be muted separately throughout.
"""
import signal
if "window" not in globals():
    from pcm_observe import (os, time, subprocess, MIXER, require, CLOCK,
                             snapshot, preview)
    from pcm_window import check_owner, compare, window, WINDOW_US

CONFIRM = "--receiver-muted-source-idle-pcm-pulse"
MAX_OWNER_US = 120000
MAX_RESTORE_US = 1200000


def mixer_request(bit):
    # The getter returns 14 states. The setter takes a selector and a value.
    # Only the first pair is consumed. Never feed back the getter array.
    require(type(bit) is int and bit in (0, 1), "mute value")
    arg = "32," + str(bit) + ",0"*12
    cmd = [MIXER, "-q", "-c", "0", "cset", "numid=81", arg]
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE, timeout=.25, check=True)


def fresh(base):
    owner = check_owner(base)
    require(0 < owner["duration_us"] <= MAX_OWNER_US, "slow owner check")
    return owner["bit"]


def valid_window(result, base):
    rows = result.get("rows", [])
    return ("error" not in result and 0 < result["elapsed_us"] < WINDOW_US and
            len(rows) == 3 and all(r["same"] and list(r["flags"]) == [1, 1, 1] and
            r["underflow"] == base["underflow"] and lo <= r["at_us"] < hi
            for r, lo, hi in zip(rows, (30000, 170000, 280000), (170000, 280000, WINDOW_US))))


def exercise():
    # The supervisor executes both fixed mixer requests. Its child can only
    # observe. Neither permission nor the timer depends on a PC round trip.
    report = dict(outcome="declined", attempted=[], software_hold=False, baseline_back=False,
                  physical_silence_verified=False, errors=[])
    try:
        start = preview()
        require(start["mode"] == "read-only" and len(start["samples"]) == 3, "preflight")
        base = start["samples"][-1]
        for row in start["samples"]:
            compare(base, row, 0)
            require(0 < row["duration_us"] <= MAX_OWNER_US, "slow baseline")
        require(fresh(base) == 0, "lost unmuted baseline")
        report["base"] = base
    except Exception as exc:
        report["errors"].append("preflight " + str(exc))
        return report

    report["outcome"] = "unresolved"
    began = CLOCK()
    try:
        report["attempted"].append(1)
        mixer_request(1)
        report["request_us"] = CLOCK()-began
        require(report["request_us"] <= 250000, "late mixer command")
        result = window(base, 1)
        report["observer"] = result
        require(valid_window(result, base), "unverified controller hold")
        report["software_hold"] = True
    except BaseException as exc:
        report["errors"].append("hold " + type(exc).__name__ + " " + str(exc))
    finally:
        # A nonzero return can follow a partial effect. Restore only a
        # currently asserted bit on the same, fresh, otherwise unchanged
        # PCM path. Never try a second write after a failed restoration.
        try:
            require(CLOCK()-began <= MAX_RESTORE_US, "expired ownership")
            rows = report.get("observer", {}).get("rows", [])
            require(all(r["same"] for r in rows), "observed a replacement route")
            bit = fresh(base)
            report["before_restore"] = bit
            report["owner_check_us"] = CLOCK()-began
            require(report["owner_check_us"] <= MAX_RESTORE_US, "stale restoration")
            if bit == 1:
                report["attempted"].append(0)
                mixer_request(0)
            else:
                report["errors"].append("no held bit to restore")
            report["restore_finished_us"] = CLOCK()-began
            require(report["restore_finished_us"] <= MAX_RESTORE_US, "late restoration")
            report["after"] = []
            for delay in (.06, .18):
                time.sleep(delay)
                row = snapshot()
                report["after"].append(row)
                compare(base, row, 0)
                require(row["duration_us"] <= MAX_OWNER_US, "slow confirmation")
            report["baseline_back"] = True
            report["outcome"] = "software pulse verified" if not report["errors"] else "interrupted"
        except BaseException as exc:
            report["errors"].append("recovery " + type(exc).__name__ + " " + str(exc))
    return report


def authorized_pcm(argv):
    require(argv == [CONFIRM] and os.uname().sysname == "Linux" and os.geteuid() == 0,
            "attended rehearsal only")
    # This short foreground process owns its recovery until it returns.
    # Ignore terminal loss and defer a keyboard interruption until it exits.
    # It cannot survive power loss, SIGKILL or a permanent kernel stall.
    old = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGHUP, signal.SIGINT)}
    try:
        return exercise()
    finally:
        for sig, disposition in old.items():
            signal.signal(sig, disposition)
