"""Single-use, supervisor-owned recovery for an offline C5 simulation.

The playback controller never owns the clock, ARM64 CPUs, acknowledgments
or undo data. This module has no TV adapter or capability to change EDID.
"""
from dataclasses import dataclass
from threading import RLock

from firmware import check
from lg_audio import INPUT, DEC, OUT, SINK, CODEC, START, STOP, GATE, CONNECT
from output import Disposition
from policy import Action, CLOSED, END, IDLE, synthetic
from transport import Transaction, simulated_input


@dataclass(frozen=True)
class Identity:
    epoch: int
    adec: int
    hdmi: int
    decoder: int
    sink: int


class Guard:
    """The sole local writer. Polling is independent of controller requests."""
    def __init__(self, machine, policy, packet, *, owner, fallback):
        self.m, self.p, self.packet = machine, policy, packet
        self.owner, self.fallback = owner, tuple(fallback)
        self.lock = RLock()
        self.state, self.reason = "new", None
        self.journal = []
        self.tx = self.model = self.snapshot = None
        self.baseline_format = None
        self.source_epoch = owner.epoch
        self.sink = owner.sink
        self.receiver_muted = self.renderer_muted = True  # Test doubles.
        self.output_sequence = 0
        self.started_ms = self.last_ms = self.clock_ms = 0

    def _owned(self):
        m, o = self.m, self.owner
        check(self.source_epoch==o.epoch and m.index==o.adec and self.sink==o.sink
              and m.r(INPUT+0x44)==o.hdmi and m.r(SINK+0x2c)==3
              and m.r(m.adec+12)==8 and m.r(INPUT+0x30)==3
              and m.r(OUT+0x14)==0x20, "owner or connection changed")
        if m.r(m.adec+10,1) or self.model is not None:
            check(m.r(DEC+0x24)==o.decoder, "decoder replaced")
        if self.model is not None:
            check(self.model.owner==(o.epoch,o.adec,o.hdmi,o.decoder), "instance replaced")
        check(self.renderer_muted and self.receiver_muted and
              (self.model is None or self.model.renderer_muted), "mute unconfirmed")

    def arm(self, now, *, fault=None):
        with self.lock:
            check(self.state=="new" and self.p.state["phase"]==IDLE, "single use")
            o, m = self.owner, self.m
            check(0<o.epoch<=0xffffffff and 0<=now<=0xffffffff-8000 and
                  o.sink and o.adec in (0,1) and o.hdmi and o.decoder,
                  "incomplete identity")
            check(self.receiver_muted and self.renderer_muted, "mute before arm")
            check(self.fallback==(2,1,0,0,1) and self.p.packet_ok(self.packet),
                  "unexpected handoff")
            check(m.policy is None and not m.guarded and m.index==o.adec and not m.edges and not m.ingress
                  and self.source_epoch==o.epoch and self.sink==o.sink and m.r(SINK+0x2c)==3
                  and m.r(OUT+0x14)==0x20 and m.hdmi==4 and m.rate==48000 and m.chan==2
                  and m.r(INPUT+0x44)==o.hdmi and m.r(m.adec+10,1)==0 and m.run(GATE)==0
                  and not m.callback_count, "expected a clean simulated decoder")
            self.started_ms = self.last_ms = self.clock_ms = now
            self.baseline_format = m.format_words()
            self.state = "arming"
            self.journal.append("armed")
            try:
                m.hold()
                self.journal.append("mute-requested")
                check(m.ctl(CONNECT,8)==0, "input selection")
                self._owned()
                m.policy, m.packet = self.p, self.packet
                m.view = synthetic(o.adec,epoch=o.epoch,clock_ms=now,observed_ms=now)
                check(m.ctl(CODEC,48)==0 and m.ctl(START)==0 and
                      m.r(DEC+0x24)==o.decoder and m.r(m.adec+10,1)==1, "decoder start")
                self.journal.append("admitted")
                check(m.earc_control(self.fallback)==0, "route")
                self.model = simulated_input(m)
                self._owned()
                self.snapshot = dict(self.model.values)
                self.tx = Transaction(self.p,m.view,self.packet,self.model)
                self.journal.append("snapshot")
                if fault is not None:
                    self.model.fault = fault
                self.tx.prepare()
                self.state = "active"
                self.journal.append("prepared")
            except Exception:
                self.recover("arm-error")
                raise

    def _invalid(self):
        try:
            self._owned()
        except ValueError:
            return "lost-ownership-or-mute"
        m = self.m
        if not m.guarded or m.mute_words()!=(1,1,1):
            return "mute-drift"
        if m.format_words()!=self.baseline_format:
            return "format-drift"
        if (m.ingress!={"input","decoder"} or m.edges!={"renderer","mixer"}
                or self.model.graph!=63 or m.r(m.adec+10,1)!=1 or m.r(m.adec+20)!=48
                or m.hdmi!=4 or m.rate!=48000 or m.chan!=2):
            return "lost-route-or-input"
        if self.model.values != {"codec":5,"mode":1,"start":1,"drop":0,
                                 "data-drop-mode":1,"drop-output-data":0}:
            return "dsp-readback"
        return None

    def poll(self, now):
        with self.lock:
            if self.state!="active":
                return self.state
            reason = self._invalid()
            if not reason:
                if now < self.clock_ms:
                    reason = "clock-reversal"
                elif now-self.started_ms >= 8000:
                    reason = "deadline"
                elif now-self.last_ms > 1500:
                    reason = "no-progress"
                elif self.p.poll(now) != Action.HOLD_MUTED:
                    reason = "policy-closed"
            if reason:
                return self.recover(reason)
            self.clock_ms = now
            return self.state

    def progress(self, now, frames, byte_count, interrupts, *, burst=11):
        with self.lock:
            if self.poll(now)!="active":
                return self.state
            try:
                result = self.tx.observe(now,frames,burst,byte_count,interrupts)
            except Exception:
                self.recover("observation-error")
                raise
            if result!=Action.HOLD_MUTED:
                return self.recover("status-dts_core_candidate" if self.p.state["candidate"]
                                    else "progress-rejected")
            self.last_ms = now
            return self.state

    def output(self, raw, *, output, epoch, adec, uid, decoder_uid, sink,
               flags, sequence, observed_ms, now):
        with self.lock:
            check(self.state!="new","inactive guard")
            # Validate the live model before trusting the message. Let the
            # C policy classify an expired message before closing its session.
            if self.state=="active":
                invalid = self._invalid()
                if invalid:
                    self.recover(invalid)
            try:
                report, control = self.m.dispatch(raw, output=output, epoch=epoch, adec=adec,
                    uid=uid, decoder_uid=decoder_uid, sink=sink, bound_sink=self.owner.sink,
                    flags=flags, sequence=sequence, prior_sequence=self.output_sequence,
                    observed_ms=observed_ms, now=now)
                check(control is None, "unexpected stock dispatch while guarded")
            except Exception:
                self.recover("status-error")
                raise
            if report["captured"] and not self.output_sequence:
                self.output_sequence = sequence
            if report["disposition"]==Disposition.ABORT_AND_RESTORE:
                self.recover("status-"+report["finding"].name.lower())
            elif self.state=="active":
                self.poll(now)
            return report

    def recover(self, reason, *, retry=False):
        """Recheck ownership before each group. Failed recovery stays unresolved."""
        with self.lock:
            if self.state in ("quiesced","closing"):
                return self.state
            if self.state=="unresolved" and not retry:
                return self.state
            check(self.state in ("arming","active","unresolved"),"no session")
            self.reason = self.reason or reason
            self.state = "closing"
            self.journal.append("retry" if retry else "fenced")
            m = self.m
            try:
                # Close the decision engine first, even on a lost device.
                if self.p.state["phase"] not in (IDLE,CLOSED):
                    self.p.step(dict(m.view,event=END), self.packet)
                self._owned()
                if m.mute_words()!=(1,1,1):
                    m.hold()
                if self.tx:
                    self.tx.close()
                    check(self.tx.closed and not self.tx.dirty and
                          self.model.values==self.snapshot and
                          self.model.values["start"]==0 and self.model.values["drop"]==1,
                          "DSP restore unconfirmed")
                self.journal.append("stopped-input")
                self._owned()
                # The policy stays CLOSED through the stock re-selection.
                if m.edges or m.r(OUT+0x38,1) or m.r(OUT+0x11,1):
                    check(m.earc_control(self.fallback)==0, "route selection failed")
                check(not m.edges and not m.r(OUT+0x38,1) and not m.r(OUT+0x11,1),
                      "output disconnect unconfirmed")
                self.journal.append("released-output")
                self._owned()
                if m.r(m.adec+10,1):
                    check(m.ctl(STOP)==0, "decoder stop failed")
                self.journal.append("stopped-decoder")
                self._owned()
                check(m.ingress=={"input"} and not m.edges and not m.r(m.adec+10,1)
                      and not m.r(INPUT+0x51,1) and m.r(INPUT+0x68,1)==1
                      and not m.run(GATE) and not m.callback_count
                      and m.mute_words()==(1,1,1)
                      and all(a[0]==1 for a in m.arguments("earc_mute"))
                      and m.format_words()==self.baseline_format
                      and self.p.state["phase"]==CLOSED, "final check failed")
                self.state = "quiesced"
            except (ValueError, OSError) as exc:
                self.journal.append(str(exc))
                self.state = "unresolved"
            except Exception:
                self.state = "unresolved"
                self.journal.append("unexpected recovery failure")
                raise
            self.journal.append(self.state)
            return self.state
