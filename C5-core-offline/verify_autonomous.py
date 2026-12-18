"""Offline evidence from both cable cycles in the same C5 session. No device access."""
import json
from autonomous_resident import test_recipe
from autonomous_source import source_program
from cable_probe import monitor
from fedora_probe import checked, profile
from verify_join import session
from verify_cables import check, edge, get, nhk, source, stable, time_of, verify_stock, STOCK, TRIAL, OPT
from verify_fedora import BASE, CUE, EMPTY, read

CODECS = ("DTS_HD", "DTS_HD", "DTS")
HDMI3 = "com.webos.app.hdmi3"


def seconds(delta):
    return round(delta / 1e6, 3)


def player(x):
    # One controller on Fedora. Each ALSA stream must own and release the LG endpoint.
    fed, = x["fed"]
    events = fed["events"]
    pid = events[0][1]
    check(events[0] == ["owner", pid] and events[-1] == ["complete", pid] and
          sum(k == "owner" for k, v in events) == 1, "Fedora controller")
    starts = [i for i, (k, v) in enumerate(events) if k == "ready"]
    ends = [i for i, (k, v) in enumerate(events) if k == "done"]
    allow, = [i for i, e in enumerate(events) if e == ["operator", True]]
    reopen, = [i for i, (k, v) in enumerate(events) if k == "reopening"]
    check(len(starts) == len(ends) == 3 and
          starts[0] < ends[0] < allow < reopen < starts[1] < ends[1] < starts[2] < ends[2],
          "source sequence")
    reduced = x["test"] == "orei"
    hashes = [v[1] for k, v in events if k == "edid"]
    check(hashes == ([EMPTY, OPT, EMPTY, TRIAL] if reduced else [EMPTY, TRIAL]) and
          events[reopen][1][1] == (8 if reduced else 1.6), "source display change")
    for i, k in enumerate(CODECS):
        source(dict(fed, events=events[starts[i]:ends[i]+1]), k, i == 0)
    return pid


def streams(x, core, lost, count):
    # Use the measured first loss and actual end of each ALSA stream for cutoffs.
    done = [t for _, t, op in x["operations"] if isinstance(op, list) and op[:2] == ["Fedora", "done"]]
    encoded = [(time_of(l), l) for l in x["out"] if "eARC Output Format : 1," in l]
    check(len(done) == len(encoded) == 3, "three encoded outputs")
    done[0] = min(lost, done[0])
    rows = x["rows"]
    changes = [(z[0][0], z[5]) for i, z in enumerate(rows) if i and z[5] != rows[i-1][5]]
    check(rows[0][5] == count-1 and [c for t,c in changes] == list(range(count, count+3)),
          "driver acceptances")
    windows = []
    for i, (ts, line) in enumerate(encoded):
        rate, ch, code = ("48000", "2", "5") if i == 2 else ("192000", "8", "7")
        check(line.endswith("1, "+rate) and any(0 <= time_of(l)-ts < 10000 and
              "ARC ??? "+ch+" ch" in l and rate+" Hz" in l for l in x["out"]), "carrier")
        check(abs(changes[i][0]-ts) < 2100000 and done[i]-ts > 10000000 and
              not any(ts < time_of(l) < done[i]-350000 and "eARC Output Format : 0," in l
                      for l in x["out"]), "interrupted or unrelated stream")
        direct = [l for l in x["out"] if "accepted" in l and 0 <= ts-time_of(l) < 250000]
        if direct:
            check(len(direct) == 1 and "hd status codec="+code+" " in direct[0], "accepted codec")
        else:
            # Only the last core status line is missing. Require the original decoder log,
            # matching inputs, fresh route matches and a second independent counter sample.
            history = core["resident"]["changes"]
            pre = [v for t,v in history if t < done[i-1]][-1]
            post = [(t,v) for t,v in history if t >= ts][0]
            t, v = post
            check((x["test"], i) == ("orei", 2) and 0 <= t-ts < 500000 and
                  v["input_starts"] == pre["input_starts"]+1 == 6 and
                  v["hd_status_accepts"] == pre["hd_status_accepts"]+1 == 6 and
                  v["calls_matched"] > pre["calls_matched"] and
                  any(done[i-1] < time_of(l) < ts and "index 0 codec 48 (DTS)" in l for l in x["out"]) and
                  any(0 <= time_of(l)-ts < 10000 and "hd name codec=5 " in l for l in core["log"]),
                  "insufficient core evidence")
        late = [z for z in rows if ts+1800000 < z[0][0] < done[i]-350000]
        n = stable(late, CODECS[i])
        check(late[-1][5] == count+i, "wrong stream")
        windows.append(dict(codec=CODECS[i], stable_samples=n, output_s=seconds(done[i]-ts),
                            status="log and counter" if direct else "decoder and counters"))
    return encoded[1][0], windows


def cycle(owner, x, baseline, instance, kind, count):
    active = kind == "active"
    lost, back = edge(x, 2 if active else 1)
    check(x["test"] == kind and x["owner"] == "auto17" and not x["exit"] and not x["errors"]
          and x["home"][:2] == [0, baseline["front"]] and x["home"][3] == x["ready"][1] == instance
          and all(z[4] == instance for z in x["rows"]) and not edge(x, 0), "residency")
    check(x["observer"] == checked(monitor()) and x["sources"] == {"DTS_HD": checked(source_program())}
          and not x.get("lab"), "unexpected controller")
    ops = x["operations"]
    check([o for _, _, o in ops if isinstance(o, str)] ==
          ["switch", "off", "on", "operator hold released", "advertisement verified",
           "automatic playback complete"] and
          [o for _, _, o in ops if isinstance(o, list) and o[0]=="start"] == [["start", "DTS_HD"]],
          "unexpected host action")
    confirm_off, confirm_on = [t for _, t, op in ops if op in ("off", "on")]
    core = owner["core"]
    events = [(t, k, v) for t,k,v in core["resident"]["edid_events"] if x["ready"][0] <= t <= x["home"][2][0]]
    def event(name):
        result, = [(t,v) for t,k,v in events if k == name]
        return result
    detached, d = event("detached")
    release, ack = event("operator release")
    permitted, mode = event("resume permitted")
    switch, request = event("automatic return")
    verified, stamp = event("rejoined")
    check(abs(lost-detached) < 1000000 and d[0] == kind and d[2:] == [instance, count] and
          lost < confirm_off < back < confirm_on <= release < permitted < switch < verified and
          mode == kind and ack and stamp == x["verified"] == [kind, instance, False, count] and
          not any(k == "send" for t,k,v in events) and
          all(z[5] == count for z in x["rows"] if lost <= z[0][0] <= switch), "return order")
    check(any(s[0] > switch and s[1:5] == [HDMI3, "eARC", baseline["profile"]["connected"],
          baseline["menu"]] and s[5][2] == TRIAL for s in x["signal"]), "post-recovery route")
    if active:
        nhk(x["nhk"])
        check(not edge(x, 1) and request == ["input", "com.webos.app.home", "external_arc"] and
              any(lost < s[0] < back and s[1] == request[1] for s in x["signal"]) and
              event("source already active")[1] == ["DTS_HD", "192000"], "Home recovery")
    else:
        off, = core["optical_counters"]
        check(request == ["receiver", HDMI3, "tv_speaker"] and
              any(lost < s[0] < back and s[2] == "None" and s[4]["soundOutput"] == "tv_speaker"
                  and s[5][2] == OPT for s in x["signal"]) and
              off["samples"] > 1000 and len(off["changes"]) == 1 and off["changes"][0][1][-1] == count
              and event("LG regenerated DTS")[1][2] == TRIAL and event("menu history")[1], "eARC recovery")
    output, windows = streams(x, core, lost, count)
    check(switch < output and (output < verified) == active, "wrong return window")
    return dict(source=player(x), disconnected_s=seconds(back-lost), release_to_action_s=seconds(switch-release),
                release_to_ma_s=seconds(output-release), release_to_verified_s=seconds(verified-release),
                outputs=windows)


def verify():
    base = get("autonomous-pre")
    owner = session(17)
    c, end = owner["core"], owner["end"]
    check(owner["session"] == checked(test_recipe()[0]) and not owner["errors"] and not owner["exit"]
          and not c["errors"] and owner["base"]["before"] == end["final"] == base["profile"] and
          owner["profile"]["temporary"] == profile(base) and owner["fed"] == STOCK and end["restored"]
          and end["templates_reset"][1:] == [True, 0] and end["stock_selection"][-1] == 0, "session")
    counters = c["driver"]["counters"]
    check(counters["input_starts"] == counters["hd_status_accepts"] == 6 and
          not counters["app_overrides"], "driver counters")
    hdmi = get("cable-auto3")
    sink = get("cable-auto2")
    identity = hdmi["ready"][1]
    check(identity and hdmi["finished"] < sink["utc"], "test order")
    a = cycle(owner, hdmi, base, identity, "active", 1)
    b = cycle(owner, sink, base, identity, "orei", 4)
    verify_stock(base, ["autonomous-final"])
    final = get("autonomous-final")
    for r in (base, final):
        r["edid"]["data"].sort(key=lambda item: item["inputPort"])
    check(base["edid"] == final["edid"], "webOS input records")
    for name in ("pre", "final"):
        f = get("fedora-autonomous-"+name)
        check(f["digest"] == STOCK and f["edid"] == base["ports"][2], "Fedora stock EDID")
    nhk(owner["nhk"])
    n = read(CUE, "mat-nhk-stock-41")
    check(n["state"] == BASE and n["moving"] and n["onn"]["hdmi"] == "stock" and
          n["onn"]["outputs"] == [["PCM_16_BIT", "48000", "0x00000003"]], "NHK PCM")
    health = [get("health-autonomous-"+name) for name in ("end", "stable")]
    for h in health:
        check(h["services"] == base["services"] and h["ram_clear"] and h["removed"] and not h["faults"]
              and h["row"][1:12] == base["row"][1:12] and "NRestarts=0" in h["audiod.service"]
              and h["audiod.service"] == get("health-join-stable")["audiod.service"], "stock health")
    interval = health[1]["clock"]-health[0]["clock"]
    check(interval >= 20000000 and health[0]["row"][-1] == health[1]["row"][-1], "PCM stability")
    return dict(driver_instance=identity, hdmi3=a, orei=b, pcm_s=seconds(interval),
                driver_checks=c["resident"]["driver_log_checks"], restored=True)


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
