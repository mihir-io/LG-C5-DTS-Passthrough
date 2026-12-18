"""Decision layer for one bounded DTS core attempt on HDMI 3.

This module has no transport. The caller supplies observations and owns each
effect, including the independent driver and model cleanup processes.
"""
from copy import deepcopy
from functools import wraps

from arc_edid import BUILTIN_DTS, Selector, coding, descriptors, digest, layout, rebuild
from arc_guard import arc_event, arc_link, arc_signal, arc_window
from arc_stock import check_control, control_preflight, fedora_result
from firmware import check

# Only this HDMI 4 side effect was verified in the model-only rehearsal.
# Port 4 has a detailed timing and is never passed to the source block writer.
FOURTH = ("d0d56b65bc6db99cb9c76678fefe5d12e0b889c65f513e8850ecb0d4ff721405",
          "35c6115a788519e03fdf75be691c61638800605c57d6c100d938b5085bf36427")

# Fedora's *other* cable reaches the receiver input at CEC 2.2.0.0 when
# this particular Yamaha is directly on HDMI 2. It confirms the decoder
# exists, but cannot confirm a DTS return path. Only for the silent probe.
RX_INPUT = "bbbe7420578cb4d19508a90ef036232a464bcf9d866c3a6f7c09bc5c0a698ca2"


def yamaha_probe(snapshot, plan, rx):
    return (isinstance(rx,bytes) and digest(rx)==RX_INPUT and
            bytes.fromhex("68030c002200") in rx and bytes.fromhex("1507503e1fc04d0200") in rx and
            snapshot["state"].get("arcSADs") is None and
            snapshot["state"].get("arcProfile")=="AC3" and
            snapshot["info"].get("earcSADs")=="26095707150750" and
            snapshot["menu"]["eArcSupport"]=="on" and
            plan.port==3 and layout(plan.trial).audio.hex()=="290957071507503d04c0" and
            dynamic_control(snapshot,plan))


def same_route(a, b):
    return all(a[k] == b[k] for k in ("menu", "services", "cache", "state", "info"))


def stable_stock(a, b):
    return (same_route(a, b) and all(a[k] == b[k] for k in ("ports", "db", "model", "controls"))
            and a.get("selector3") == b.get("selector3"))


def supports_core(arc_sads):
    """Accept a raw ARC SAD list or a CTA audio block. Stale eARC lists
    and source-facing TrueHD+dts records provide no receiver evidence.
    """
    if not isinstance(arc_sads, str) or not 6 <= len(arc_sads) <= 64:
        return False
    try:
        data = bytes.fromhex(arc_sads)
        if len(data) % 3 == 0:
            data = bytes([32+len(data)]) + data
        items = descriptors(data)
    except ValueError:
        return False
    return any(coding(x) == 7 and (x[0] & 7) >= 5 and x[1] & 4 and x[2] >= 192 for x in items)


def counters(c, playing):
    expected = dict(mode=7, selftest_passed=1, gate_open=1, gate_opened_by_us=1,
                    probe_registered=1, input_probes_registered=2, hd_probes_registered=2,
                    mute_registered=1, app_route=0, app_overrides=0, mix_clears=0,
                    hd_name_fixes=0, format_changes=0)
    check(all(c[k] == value for k, value in expected.items()), "unexpected driver scope")
    check(c["input_starts"] == c["hd_status_accepts"] == int(playing)
          and c["overrides"] == c["calls_matched"] and
          int(playing) <= c["calls_matched"] <= 5 * int(playing)
          and 0 <= c["mute_fixes"] <= 8 * int(playing)
          and (c["input_properties"] > 0 if playing else c["input_properties"] == 0),
          "unexpected core activity")


def dynamic_control(snapshot, plan):
    """Only an already dynamic input can use the earlier audio-only EIM request."""
    a = layout(plan.stock)
    edid = snapshot["controls"]
    rows = [x for x in edid.get("data", []) if x.get("inputPort") == plan.port]
    devices = [x for x in edid.get("deviceInfo", [])
               if x.get("inputPort") == plan.port and x.get("outputType") == "external_arc"]
    if len(rows) != 1 or len(devices) != 1 or edid.get("returnValue") is not True:
        return False
    row, dev = rows[0], devices[0]
    return (row.get("ctrlType") == 2 and dev.get("dynamicEdid") is True and
            row.get("sads") == dev.get("SADs") == a.audio.hex() and
            row.get("sadb") == dev.get("SADB") == a.speaker.hex())


def checked_step(method):
    """After a failed transition the only operations left are cleanup and verification."""
    @wraps(method)
    def apply(self, *args, **kwargs):
        check(self.state not in ("closed", "aborted", "restoring"), "trial already stopped")
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.state = "aborted"
            raise
    return apply


class Trial:
    """Advance on fresh, mutually consistent observations. No retries on a lost reply."""
    def __init__(self, pcm, ac3):
        check((pcm["codec"], ac3["codec"]) == ("PCM", "AC3"), "missing stock controls")
        self.plan = check_control(pcm)
        check(check_control(ac3) == self.plan and
              stable_stock(pcm["tv"]["after"], ac3["pre"]) and
              pcm["tv"]["after"]["end"] < ac3["pre"]["begin"], "reference changed")
        self.base = deepcopy(ac3["tv"]["after"])
        self.state = "stock"
        self.last = self.base["end"]
        self.started = None
        self.owner = 0
        self.sent = None
        self.restore_sent = False

    def fresh(self, snap, now, port, owner):
        check(self.last < snap["begin"] <= snap["sample"]["begin"] <=
              snap["sample"]["end"] <= snap["end"] <= now < snap["begin"] + 4000000,
              "stale observation")
        check(now - snap["end"] < 750000, "late decision")
        arc_link(snap, port, owner)
        check(same_route(snap, self.base), "ARC route changed")
        self.last = snap["end"]

    @checked_step
    def prepare(self, snapshot, source, now, *, probe_rx=None):
        check(self.state == "stock", "already prepared")
        self.fresh(snapshot, now, 1, 0)
        check(stable_stock(snapshot, self.base) and
              control_preflight(snapshot, source) == self.plan, "baseline changed")
        check(supports_core(snapshot["state"].get("arcSADs")) or
              yamaha_probe(snapshot,self.plan,probe_rx), "receiver DTS capability unconfirmed")
        if dynamic_control(snapshot, self.plan):
            self.selector = Selector(True, layout(self.plan.stock).audio.hex())
        else:
            # The visible built-in table cannot establish these two values.
            # A separate observation is required before computing a reversible update.
            self.selector = snapshot.get("selector3")
            check(isinstance(self.selector, Selector) and self.selector.dynamic is False,
                  "static or unconfirmed LG table")
        self.selector.values(self.plan)
        self.state = "prepared"

    @checked_step
    def announcement(self, snapshot, now, factory_after):
        """None selects a RAM-only attempt with the original model unchanged."""
        check(self.state == "prepared", "duplicate EDID request")
        self.fresh(snapshot, now, 1, 0)
        if factory_after is None:
            check(stable_stock(snapshot,self.base) and self.selector.dynamic,"stock model changed")
            self.db, self.model = self.base["db"], self.base["model"]
        else:
            self.db = dict(self.base["db"], **{"configd_factory_db.json": factory_after})
            self.model = "TrueHD+dts"
            check(self.db != self.base["db"] and snapshot["db"] == self.db and
                  snapshot["model"] == self.model and self.original_selector(snapshot),
                  "model or control changed")
        allowed = [self.plan.stock]
        if not self.selector.dynamic:
            allowed.append(rebuild(self.plan.stock, BUILTIN_DTS, b""))
        check(snapshot["ports"][:2] == self.base["ports"][:2] and
              bytes.fromhex(snapshot["ports"][2]) in allowed, "unexpected model side effect")
        if snapshot["ports"][3] != self.base["ports"][3]:
            check(tuple(digest(bytes.fromhex(s["ports"][3])) for s in (self.base, snapshot)) == FOURTH,
                  "unknown HDMI 4 change")
        self.policy_ports = list(snapshot["ports"])
        self.active_ports = list(snapshot["ports"])
        self.active_ports[2] = self.plan.trial.hex()
        self.state = "sent"
        self.sent = now
        return (3, self.selector.values(self.plan))

    def original_selector(self, snapshot):
        if self.selector.dynamic:
            return dynamic_control(snapshot, self.plan)
        return snapshot.get("selector3") == self.selector

    def trial_selector(self, snapshot):
        if self.selector.dynamic:
            # The EIM request leaves the external-input service proposal alone.
            return dynamic_control(snapshot, self.plan)
        return snapshot.get("selector3") == Selector(True, layout(self.plan.trial).audio.hex())

    def active(self, snapshot, now, port, owner):
        if hasattr(self,"generated"):
            self.check_generated(snapshot,now,owner)
            return
        self.fresh(snapshot, now, port, owner)
        check(snapshot["model"] == self.model and snapshot["db"] == self.db and
              snapshot["ports"] == self.active_ports and self.trial_selector(snapshot),
              "unexpected trial profile")

    @checked_step
    def waiting(self,snap,stats,now):
        check(self.state=="sent" and 0<now-self.sent<11000000 and snap["owner"]>0,
              "invalid ARC wait")
        self.owner=snap["owner"]
        self.fresh(snap,now,1,self.owner)
        check(snap["model"]==self.model=="TrueHD+dts" and snap["db"]==self.db and
              snap["ports"]==self.policy_ports and self.original_selector(snap),"wrong policy")
        counters(stats,False)
        arc_signal(snap["sample"],1,"PCM",self.owner,digest(bytes.fromhex(self.base["ports"][0])))
        self.state="selecting"

    def check_generated(self,s,now,owner):
        check(self.last<s["begin"]<=s["sample"]["begin"]<=s["sample"]["end"]<=s["end"]<=now
              and now<s["begin"]+4000000 and now-s["end"]<750000,"stale generated profile")
        arc_link(s,3,owner,regenerated=True)
        expected=self.generated
        check(s["db"]==self.db and all(s[k]==expected[k] for k in
              ("state","info","menu","controls","services","cache")) and
              [digest(bytes.fromhex(p)) for p in s["ports"]]==expected["links"],
              "unexpected LG ARC proposal")
        self.last=s["end"]

    @checked_step
    def generated_ready(self,s,stats,now,expected,fedora):
        check(self.state=="selecting" and 0<now-self.last<10000000,"late ARC transition")
        self.generated=expected
        self.check_generated(s,now,self.owner)
        check(fedora["edid"]==s["ports"][2] and fedora["digest"]==expected["links"][2],
              "source has not reacquired HDMI 3")
        counters(stats,False)
        self.started=now
        self.state="playing"

    @checked_step
    def arm(self, snapshot, fedora, now):
        check(self.state == "sent" and 0 < now - self.sent < 10500000, "EDID readback expired")
        self.active(snapshot, now, 1, 0)
        check(fedora["digest"] == self.plan.hashes[1] and fedora["edid"] == self.plan.trial.hex(),
              "source lacks exact core profile")
        arc_signal(snapshot["sample"], 1, "PCM", 0, digest(bytes.fromhex(self.base["ports"][0])))
        self.state = "armed"

    @checked_step
    def opened(self, snapshot, stats, now):
        check(self.state == "armed" and snapshot["owner"] > 0 and
              0 < now - self.last < 12000000, "load window")
        self.owner = snapshot["owner"]
        self.active(snapshot, now, 1, self.owner)
        counters(stats, False)
        arc_signal(snapshot["sample"], 1, "PCM", self.owner, digest(bytes.fromhex(self.base["ports"][0])))
        self.started = now
        self.state = "playing"

    @checked_step
    def observe(self, snapshot, stats, frames, log, now):
        check(self.state == "playing" and 0 < now - self.started < 20000000, "expired trial")
        self.active(snapshot, now, 3, self.owner)
        counters(stats, True)
        check(self.started < frames[0]["begin"] <= frames[-1]["end"] <= snapshot["begin"],
              "wrong playback window")
        target = self.generated["links"][2] if hasattr(self,"generated") else self.plan.hashes[1]
        slot = arc_window(frames, 3, "DTS", self.owner, target)
        check(slot == arc_signal(snapshot["sample"], 3, "DTS", self.owner, target),
              "decoder changed")
        event = arc_event(log, self.started, snapshot["end"], "DTS", slot)
        check(event <= frames[-1]["end"] - 1600000, "late DTS event")
        self.state = "observed"

    def restore_request(self, snapshot, now):
        """Run after driver removal and guarded model rollback. LG may have
        restored the source automatically. Avoid a second hot-plug pulse.
        """
        check(self.state != "closed", "trial finished")
        observed = self.state == "observed"
        self.complete = False
        self.state = "restoring"
        self.fresh(snapshot, now, 1, 0)
        check(snapshot["model"] == self.base["model"] and snapshot["db"] == self.base["db"]
              and snapshot["ports"][:2] + snapshot["ports"][3:] ==
              self.base["ports"][:2] + self.base["ports"][3:], "model or other ports unrestored")
        current = bytes.fromhex(snapshot["ports"][2])
        if current == self.plan.stock:
            check(stable_stock(snapshot, self.base), "incomplete automatic restoration")
            self.complete = observed
            return None
        check(self.sent is not None and current == self.plan.trial and not self.restore_sent and
              self.trial_selector(snapshot), "unowned or repeated restore")
        self.restore_sent = True
        self.complete = observed
        return (3, self.selector.values(self.plan, restore=True))

    def finish(self, snapshot, fedora, now, removal=None, source=None):
        """Confirm exact recovery even after declining or interrupting a trial.
        Never infer delivery to the receiver from a successful rollback.
        """
        check(self.state != "closed", "already finished")
        self.fresh(snapshot, now, 1, 0)
        check(stable_stock(snapshot, self.base) and
              control_preflight(snapshot, fedora) == self.plan, "restore incomplete")
        if self.owner:
            check(removal and removal["owner"] == self.owner and
                  all(removal[k] is True for k in ("restored", "removed", "ram_clear")),
                  "unverified driver cleanup")
        complete = self.state == "restoring" and self.complete
        self.state = "closed"
        if complete:
            fedora_result(source, "DTS", self.plan.hashes[1])
        return complete
