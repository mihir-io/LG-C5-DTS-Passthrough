"""Read-only companion to pcm_observe. Can be concatenated in memory.
The child only observes. The supervisor owns the timer and never depends
on the child's property files for its separate route / mixer check.
"""
import select
if "snapshot" not in globals():
    from pcm_observe import (os, time, json, require, identity, cget, CLOCK,
                             observed, route, PCM, preview, snapshot)

WINDOW_US = 400000
FIELDS = ("graph", "source", "decoder", "gain", "controller", "output")


def check_owner(base):
    start = CLOCK()
    expected = {k: base[k] for k in FIELDS}
    require(route() == expected and cget(91) == [1] and cget(92) == PCM, "changed route")
    mixer = cget(81)
    require(mixer[:5] + mixer[6:] == base["mixer"][:5] + base["mixer"][6:],
            "other outputs changed")
    require(route() == expected, "route changed during check")
    return dict(bit=mixer[5], duration_us=CLOCK()-start)


def compare(base, row, bit):
    require(identity(row) == identity(base), "changed identity or output")
    require(row["underflow"] == base["underflow"], "underflow changed")
    require(observed(row) == (bit, bit, bit), "cache or controller disagreement")


def watch(base, bit, began, delay, sample):
    rows = []
    if delay:
        time.sleep(delay)  # Only delay this diagnostic process, never the driver.
    for target in (30000, 170000, 280000):
        time.sleep(max(0, began + target - CLOCK())/1e6)
        require(CLOCK() < began + WINDOW_US, "observer late")
        row = sample()
        rows.append(dict(at_us=CLOCK()-began, flags=observed(row), underflow=row["underflow"],
                         duration_us=row["duration_us"], same=identity(row)==identity(base)))
        try:
            compare(base, row, bit)
        except ValueError as exc:
            return dict(error=str(exc), rows=rows)
    return dict(rows=rows)


def window(base, bit, delay=0, sample=snapshot):
    began = CLOCK()
    stop = began + WINDOW_US
    rd, wr = os.pipe()
    try:
        pid = os.fork()
    except BaseException:
        os.close(rd)
        os.close(wr)
        raise
    if not pid:
        try:
            os.close(rd)
            try:
                result = watch(base, bit, began, delay, sample)
            except BaseException as exc:
                result = dict(error=type(exc).__name__)
            raw_result = json.dumps(result).encode()
            if len(raw_result) <= 2048:
                os.write(wr, raw_result)
        finally:
            os._exit(0)
    result = dict(error="observer deadline")
    try:
        # A late or absent observer cannot defer the supervisor's decision.
        while CLOCK() < stop:
            left = max(0, stop-CLOCK())/1e6
            if not select.select([rd], [], [], min(.02, left))[0]:
                continue
            data = os.read(rd, 2048)
            if CLOCK() < stop:
                result = json.loads(data) if data else dict(error="empty report")
            break
        result["elapsed_us"] = CLOCK()-began
    finally:
        os.close(rd)
        os.waitpid(pid, os.WNOHANG)
    return result


def dry_sequence():
    base = preview()
    row = base["samples"][-1]
    runs = []
    for delay in (0, .65):
        ready = check_owner(row)
        require(ready["bit"] == 0, "baseline mute changed")
        start = CLOCK()
        report = window(row, 0, delay)
        finish = check_owner(row)
        elapsed = CLOCK()-start
        require(finish["bit"] == 0, "baseline mute changed")
        runs.append(dict(local_sleep_us=int(delay*1e6), before=ready, observer=report,
                         independent=finish, check_finished_us=elapsed))
        if delay:
            time.sleep(.28)  # Allow the sleeping child to finish before final reads.
    final = snapshot()
    compare(row, final, 0)
    return dict(baseline=base, runs=runs, final=final)
