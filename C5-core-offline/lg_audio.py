"""Narrow, offline execution of the 33.31.69 C5 audio functions.

Every address below is an image offset or a private Unicorn fixture address.
Only the decoder's local capability result and the output function's arguments
can receive an alternative value. Original instructions are never rewritten.
"""
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm64_const import UC_ARM64_REG_X0 as X0, UC_ARM64_REG_X30 as LR, UC_ARM64_REG_SP as SP, UC_ARM64_REG_PC as PC

from firmware import check, IMAGE, sha256
from policy import Action, OUTPUT

# Link-time bias for constant strings in this particular local file.
LINK = 0xffffffc010088000
# Driver state is BSS, outside the captured .text and data. ADEC records are
# 0x60 apart, renderer slots 0x18 apart, and input slots 0x10 apart.
AUDIO = 0x25A2218
ROUTER = 0x25A2368
INPUT, DEC, RENDER, MIXER, OUT, SINK, NODE, CONTROL, STATUS = range(0x3010000, 0x30A0000, 0x10000)
RETURN = 0x3200000
GATE, CODEC, START, CONNECT = 0xC698A0, 0xC46140, 0xC45750, 0xC47660
ROUTE, CALLBACK, SELECT, HAL = 0xC4DA60, 0xC2BD44, 0xC2B684, 0xC6E1D4
HDMI_SETUP = 0xC1C910
EARC_CTL = 0xC52900
STOP = 0xC46BD4
INPUT_PREPARE = 0xC1B8F0
TRACKED = {
    0xC1F350:"set_codec", 0xC20000:"decoder_start", INPUT_PREPARE:"input_prepare",
    0xC1B810:"input_drop", 0xC1BAD0:"input_stop",
}
RUN_NESTED = {GATE, 0xC1BBF0, 0xC1BC00, 0xC20110, HDMI_SETUP, 0xC484B0, 0xC1CDF0, SELECT,
              0xC3E3E0, 0xC4D5E0, 0xC4E450, 0xC4E680, 0xC4C060, 0xC4AAD0,
              0xC20670, 0xC4BB44, 0xC4A9E0, 0xC1E930, 0xC3C430,
              0xC23070, 0xC23080, ROUTE, 0xC1D974, *TRACKED}
# Consumed in a private test CPU. An unexpected call fails the test.
STUBS = {
    0xBAB850:"log", 0xC13E30:"notification", 0xFFF920:"lock", 0xFFE760:"unlock",
    0xC17A60:"connect", 0xC16DE0:"disconnect", 0xC191F0:"connect_renderer",
    0xC15E74:"lookup", 0xC409B0:"decoder_config", 0xC202B0:"decoder_property",
    0xC1C190:"input_callback", 0xC1EB90:"decoder_callback",
    0xC23CE0:"renderer_property", 0xC23130:"renderer_start",
    0x996F80:"hdmi_query", 0x994430:"hdmi_info", 0xC06C20:"property",
    0xC6A4A4:"input_resource", 0xC1B5B0:"input_clock", 0xC1A100:"dummy_query",
    0xC06E44:"get_property", 0xC1E9C0:"decoder_post_config",
    0xC2F460:"clock_stop", 0xC233F0:"renderer_stop", 0xC1EDB0:"decoder_stop_callback",
    0xC1C3B0:"input_stop_callback",
    0xC2C220:"output_set_format", 0xC26860:"mixer_config", 0xC26BA0:"mixer_enable",
    0xC2FC90:"output_clock", 0xC6E510:"earc_mute", 0xC6E684:"earc_channels",
    HAL:"earc_format", 0xC6DD90:"earc_finish", 0xC20660:"set_source",
    0xC18440:"new_input", 0xC1BDA4:"bind_input", 0xC1D130:"input_options",
    0xC273B0:"mixer_transition", 0xC27630:"mixer_reset", 0xC4D934:"output_transition",
    0xC4B8C0:"pcm_output", 0xC18C00:"disconnect_renderer",
    0xC55E30:"legacy_ddp_query", 0xFC5A40:"zero", 0xC3C2A0:"notify_output",
}


def word_at(buf, pos, n=4):
    return int.from_bytes(buf[pos:pos+n], 'little')


class C5:
    nested = RUN_NESTED
    tracked = TRACKED
    stubs = STUBS
    stack_top = RETURN

    def __init__(self, image):
        check(sha256(image).hexdigest() == IMAGE, "not the pinned C5 image")
        self.image = image
        self.u = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.u.mem_map(0x1000, 0x2800000-0x1000)
        self.u.mem_write(0x1000, image[0x1000:])
        self.u.mem_protect(0xc00000, 0x100000, UC_PROT_READ | UC_PROT_EXEC)
        self.u.mem_map(0x3000000, 0x200000)
        # Trace the original kernel image only. A separately linked offline
        # adapter occupies another address range and needs no instruction shim.
        self.u.hook_add(UC_HOOK_CODE, self._instruction,begin=0x1000,end=len(image)-1)
        self.reset()

    def w(self, a, v, n=4):
        self.u.mem_write(a, int(v).to_bytes(n, "little"))

    def r(self, a, n=4):
        return int.from_bytes(self.u.mem_read(a, n), "little")

    def reset(self, index=1, hdmi=4, rate=48000, chan=2, active=False, connected=True):
        self.index, self.hdmi, self.rate, self.chan = index, hdmi, rate, chan
        self.calls, self.props, self.decisions, self.gates = [], [], [], []
        self.ingress, self.edges, self.failed_edge = set(), set(), None
        self.stuck_disconnect = None  # Return success without releasing this test link.
        self.decoder_reply, self.dummy_reply = 0x700 + index, 0
        self.view = self.policy = self.packet = None
        self.adec = d = AUDIO + 0x20 + 0x60 * index
        renderer = AUDIO + 0xe0 + 0x18 * index
        self.u.mem_write(AUDIO, bytes(0x600))
        for p in (INPUT, DEC, RENDER, MIXER, OUT, SINK, NODE, CONTROL, STATUS):
            self.u.mem_write(p, bytes(0x400))
        for debug in (0x226f618, 0x226f9a0, 0x226a8d0, 0x2269168, 0x2269200):
            self.w(debug, 0)
        if connected:
            self.w(AUDIO + index*16, INPUT, 8)
            self.w(AUDIO + index*16 + 8, 3)
            self.w(d + 0xc, 8)
        self.w(INPUT+0x28, index)
        self.w(INPUT+0x2c, 2)
        self.w(INPUT+0x30, 3)
        self.w(INPUT+0x44, 0x21c0003 if index else 0x21d0001)
        self.w(DEC+0x20, 0x600 + index)  # Synthetic decoderbin instance.
        self.w(DEC+0x34, 8)
        self.w(0x226ba58+4*index, 1000)  # Normal playback, 1x.
        self.w(d, DEC, 8)
        self.w(d+8, 1, 1)
        self.w(renderer, RENDER, 8)
        self.w(renderer+8, 1, 1)
        self.w(ROUTER, 1, 1)
        self.w(ROUTER+8, MIXER, 8)
        self.w(ROUTER+0x10, OUT, 8)
        self.w(OUT, ROUTER+0x10, 8)
        self.w(ROUTER+0x20, NODE, 8)
        self.w(NODE, ROUTER+0x20, 8)
        self.w(NODE+0x14, 1)
        self.w(NODE+0x18, index)
        self.w(ROUTER+0x1b4, 1)
        self.w(ROUTER+0x1b8, index)
        self.w(ROUTER+0x1a4, 0x20)
        self.w(ROUTER+0x554, 1, 1)
        self.w(ROUTER+0x19b, 1, 1)
        self.w(ROUTER+0x4c+12*index, 1)
        self.w(OUT+0x14, 0x20)
        self.w(OUT+0x18, SINK, 8)
        self.w(OUT+0x30, int(active), 1)
        self.w(OUT+0x31, int(active), 1)
        self.w(SINK+0x2c, 3)

    def _instruction(self, u, pc, size, _):
        if pc in self.tracked:
            self.calls.append((self.tracked[pc], tuple(u.reg_read(X0+j) for j in range(8))))
        if pc == ROUTE:
            args = tuple(u.reg_read(X0+j) for j in range(5))
            self.calls.append(("route_in", args))
            if self.policy is not None and args[1] == OUT and args[0] == self.index:
                self.view.update(mix=args[4], original_format=args[2], original_bypass=args[3])
                p = self.decide(OUTPUT, self.index)
                if p["action"] == Action.REQUEST_BYPASS:
                    u.reg_write(X0+2, p["route_codec"])
                    u.reg_write(X0+3, p["bypass"])
                    u.reg_write(X0+4, p["mix"])
            self.calls.append(("route_effective", tuple(u.reg_read(X0+j) for j in range(5))))
        if pc == CODEC + 0xd0:  # stock audio support call has returned
            stock = u.reg_read(X0) & 255
            self.gates.append(stock)
            if self.policy is not None and stock == 0:
                request = u.reg_read(X0+19) & 0xffffffff
                index = u.reg_read(X0+22) & 0xffffffff
                check(index == self.index and request == self.r(self.adec+0x14), "codec frame")
                check(self.view["event"] == 0, "expected codec request")
                decision = self.decide(0, index)
                if decision["action"] == Action.ACCEPT_CORE:
                    u.reg_write(X0, 1)
        op = word_at(self.image, pc)
        if op & 0xfc000000 != 0x94000000:
            return
        imm = op & 0x3ffffff
        dest = pc + 4 * (imm if imm < (1 << 25) else imm - (1 << 26))
        if dest in self.nested:
            return
        check(dest in self.stubs, f"unmodelled call {pc:x} -> {dest:x}")
        name = self.stubs[dest]
        args = tuple(u.reg_read(X0+j) for j in range(8))
        self.calls.append((name, args))
        ret = 0
        if name == "connect" and args[:4] in ((INPUT,256,DEC,256),(DEC,256,RENDER,256)):
            link = "input" if args[0] == INPUT else "decoder"
            if self.failed_edge == link:
                ret = 0xffffffff
            else:
                self.ingress.add(link)
        elif name == "connect_renderer" and args[1:5] == (self.index,256,MIXER,256):
            if self.failed_edge == "renderer":
                ret = 0xffffffff
            else:
                self.edges.add("renderer")
        elif name == "connect" and args[:4] == (MIXER,256,SINK,0):
            if self.failed_edge == "mixer":
                ret = 0xffffffff
            else:
                self.edges.add("mixer")
        elif (name == "disconnect_renderer" and args[:2] == (MIXER,256)
              and self.stuck_disconnect != "renderer"):
            self.edges.discard("renderer")
        elif (name == "disconnect" and args[:2] == (RENDER,256)
              and self.stuck_disconnect != "decoder"):
            self.ingress.discard("decoder")
        elif (name == "disconnect" and args[:2] == (SINK,0)
              and self.stuck_disconnect != "mixer"):
            self.edges.discard("mixer")
        elif name == "lookup":
            key = self.image[args[0]:args[0]+16].split(b'\0')[0]
            if args[1] == self.index:
                ret = {b"decoder": DEC, b"input": INPUT, b"renderer": RENDER}.get(key,0)
        elif name == "zero":
            check(args[2] <= 256 and args[1] == 0, "unexpected clear")
            self.u.mem_write(args[0], bytes(args[2]))
            ret = args[0]
        elif name == "set_source":
            self.w(DEC+0x34, args[1])
        elif name == "hdmi_info":
            for offset, value in enumerate((self.hdmi, self.rate, self.chan), 1):
                self.w(args[1]+offset*4, value)
        elif name == "property":
            key = self.image[args[1]:args[1]+48].split(b'\0')[0].decode("ascii")
            val = args[2]
            if key.endswith("=%s"):
                offset = val-LINK if val >= LINK else val
                check(0 < offset < len(self.image)-32, "invalid audio property")
                val = self.image[offset:offset+32].split(b'\0')[0].decode("ascii")
            elif key == "connect=1":
                val = 1
            self.props.append((args[0], key, val))
        elif name == "dummy_query":
            ret = self.dummy_reply
        elif name == "get_property":
            check(self.image[args[1]:args[1]+12]==b"decoder-uid\0", "unexpected DSP query")
            self.w(args[2],self.decoder_reply)
        elif name == "new_input":
            ret = INPUT
        elif name == "bind_input":
            self.w(INPUT+0x2c, args[2])
            self.w(INPUT+0x30, args[3])
        u.reg_write(X0, ret)
        u.reg_write(LR, pc+4)
        u.reg_write(PC, pc+4)

    def execute_driver(self,entry):
        self.u.emu_start(entry,RETURN,count=20000)

    def run(self, entry, *args):
        u = self.u
        for i in range(29):
            u.reg_write(X0+i, 0)
        for i, v in enumerate(args):
            u.reg_write(X0+i, v)
        u.reg_write(SP, self.stack_top-16)
        u.reg_write(LR, RETURN)
        self.execute_driver(entry)
        check(u.reg_read(PC)==RETURN and u.reg_read(SP)==self.stack_top-16, f"bad return from {entry:x}")
        return u.reg_read(X0) & 0xffffffff

    def arguments(self, name):
        return [args for what,args in self.calls if what == name]

    def decide(self, kind, index):
        d = self.adec
        v = dict(self.view, event=kind, adec=index, adec_open=self.r(d+8,1),
                 adec_started=self.r(d+10,1), connection=self.r(d+12), public_codec=self.r(d+20),
                 port=self.r(INPUT+0x30), dsp_uid=self.r(INPUT+0x44), output_mask=self.r(OUT+0x14),
                 hdmi_type=self.hdmi, hz=self.rate, channels=self.chan,
                 speed=self.r(0x226ba58+4*index), decoder_uid=self.r(DEC+0x24))
        self.view = v
        plan = self.policy.step(v, self.packet)
        self.decisions.append(plan)
        return plan

    def ctl(self, entry, value=0):
        self.w(CONTROL+0x48, self.index, 8)
        self.w(CONTROL+0x50, value, 8)
        return self.run(entry, 0, CONTROL)

    def route(self, codec=0, bypass=0, mix=0):
        return self.run(ROUTE, self.index, OUT, codec, bypass, mix)

    def earc_control(self, fields):
        check(len(fields) == 5, "eARC control size")
        for i, value in enumerate(fields):
            self.w(CONTROL + 0x48 + i*8, value, 8)
        return self.run(EARC_CTL, 0, CONTROL)

    def callback(self, event):
        # Do not dispatch a label the image cannot represent.
        if self.policy and not self.policy.status_allowed(self.r(SINK+0x2c),event):
            return None
        check(0 <= event <= 4, "unverified eARC output format")
        for i, value in enumerate((event, 2, 48000, 2)):
            self.w(STATUS+4*i, value)
        self.w(SINK+0x44, 0xffffffff)
        self.run(CALLBACK, STATUS, 16, SINK)
        return self.r(SINK+0x44)
