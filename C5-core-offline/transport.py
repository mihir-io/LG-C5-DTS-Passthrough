"""Memory-only DSP property and recovery model. No device I/O implementation."""
from dataclasses import dataclass, field

from firmware import check
from policy import Action, GRAPH, PROGRESS, END
from lg_audio import INPUT, DEC, RENDER, MIXER, SINK


@dataclass
class Model:
    owner: tuple
    values: dict
    graph: int
    renderer_muted: bool = True
    fault: tuple = ()
    log: list = field(default_factory=list)

    def write(self, key, value):
        n = len(self.log)
        self.log.append((key, value))
        if self.fault == ("write", n):
            raise IOError("simulated rejected write")
        self.values[key] = value
        if key == "start" and value:
            self.values["drop"] = 1  # Exercise the G5 start side effect.
        if self.fault == ("readback", n) or self.values.get(key) != value:
            raise IOError("simulated mismatched readback")


def graph_bits(machine, *, gain_link, exclusive):
    """Distinguish emulated connection requests from hypothetical DSP readback."""
    renderer = any(args[1:5] == (machine.index, 256, MIXER, 256)
                   for args in machine.arguments("connect_renderer"))
    mixer = any(args[:4] == (MIXER, 256, SINK, 0) for args in machine.arguments("connect"))
    links = {args[:4] for args in machine.arguments("connect")}
    hdmi = (INPUT, 256, DEC, 256) in links
    decoder = (DEC, 256, RENDER, 256) in links
    return (int(renderer) | (int(mixer)<<1) | (int(gain_link)<<2) | (int(exclusive)<<3)
            | (int(hdmi)<<4) | (int(decoder)<<5))


def simulated_input(machine):
    # Collect requests emitted by the emulated driver. The initial stopped
    # state and gain readbacks are test inputs, not observed acknowledgments.
    uid = machine.r(INPUT + 0x44)
    props = {key.split("=")[0]:v for obj,key,v in machine.props if obj == uid}
    check({"hdmi-port","sampling-freq","codec","mode","data-drop-mode","drop-output-data","drop"}
          <= props.keys(),
          "incomplete HDMI property evidence")
    check(props["hdmi-port"] == 3 and props["sampling-freq"] == 48000, "wrong DSP")
    baseline = {"codec":props["codec"], "mode":props["mode"],
                "data-drop-mode":props["data-drop-mode"],
                "drop-output-data":props["drop-output-data"],
                "start":props.get("start",0), "drop":props["drop"]}
    # Only the mock graph can acknowledge the stubbed link calls. On real
    # hardware gain linkage, actual edges and competing outputs need readback.
    bits = graph_bits(machine, gain_link=True, exclusive=True)
    if "renderer" not in machine.edges:
        bits &= ~1
    if "mixer" not in machine.edges:
        bits &= ~2
    if "input" not in machine.ingress:
        bits &= ~16
    if "decoder" not in machine.ingress:
        bits &= ~32
    return Model((machine.view["epoch"],machine.index,uid,machine.view["decoder_uid"]), baseline, bits)


class Transaction:
    """Exercise ordered changes and failure handling on the model only.

    The original property set belongs to the stopped DSP at handoff, not
    to the prior PCM stream. Higher-level teardown is tested separately.
    """
    def __init__(self, policy, view, packet, model):
        self.policy, self.view, self.packet = policy, dict(view), packet
        self.model = model
        self.owner = (view["epoch"], view["adec"], view["dsp_uid"], view["decoder_uid"])
        self.original = dict(model.values)
        self.dirty = False
        self.closed = False

    def _write(self, key, value):
        check(self.model.owner == self.owner, "instance replaced")
        check(self.model.renderer_muted, "unverified renderer mute")
        self.dirty = True
        self.model.write(key, value)

    def _step(self, event, **facts):
        m = self.model
        props = m.values
        check(not self.closed and m.owner == self.owner and m.renderer_muted, "lost ownership or mute")
        snapshot = dict(self.view, event=event, graph=m.graph, dsp_started=props["start"],
                        dsp_mode=props["mode"], dsp_codec=props["codec"], drop=props["drop"],
                        data_drop_mode=props["data-drop-mode"], output_drop=props["drop-output-data"])
        snapshot.update(facts)
        return self.policy.step(snapshot, self.packet)

    def prepare(self):
        plan = self._step(GRAPH)
        check(plan["action"] == Action.PREPARE_DSP, "DSP request declined")
        for key, value in [("codec", plan["dsp_codec"]), ("mode", plan["dsp_mode"]),
                           ("data-drop-mode", plan["data_drop_mode"]), ("drop-output-data", 0),
                           ("start",1), ("drop",0)]:
            self._write(key, value)
        return dict(self.model.values)

    def observe(self, now, frames, es_type, es_in, irq):
        result = self._step(PROGRESS, clock_ms=now, observed_ms=now, source_frames=frames,
                            es_type=es_type, es_in=es_in, irq=irq)["action"]
        if result == Action.RESTORE:
            self.close()
        return result

    def tick(self, now):
        result = self.policy.poll(now)
        if result == Action.RESTORE:
            self.close()
        return result

    def close(self):
        if self.closed:
            return
        self.policy.step(dict(self.view,event=END), self.packet)
        if self.dirty:
            # No blind replay on a replacement. A failed quiesce prevents
            # any later writes, and no failed readback counts as success.
            self._write("drop",1)
            self._write("start",0)
            for k in ("codec","mode","data-drop-mode","drop-output-data","start","drop"):
                self._write(k, self.original[k])
            check(self.model.values == self.original, "restore mismatch")
            self.dirty = False
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
