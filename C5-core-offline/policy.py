"""Call the compiled freestanding C5 policy in an isolated AArch64 CPU."""
import io
import struct
from enum import IntEnum

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import UC_ARM64_REG_X0 as X0, UC_ARM64_REG_X30 as LR, UC_ARM64_REG_SP as SP, UC_ARM64_REG_PC as PC

from firmware import check

DECODER, OUTPUT, GRAPH, PROGRESS, END = range(5)
IDLE, ACCEPTED, ROUTED, CONFIGURED, MEASURING, CLOSED = range(6)


class Action(IntEnum):
    STOCK, ACCEPT_CORE, REQUEST_BYPASS, PREPARE_DSP, HOLD_MUTED, RESTORE = range(6)


FLAGS = (1 << 14) - 1
SAMPLE = """event flags clock_ms observed_ms epoch source_frames selected_adec
adec adec_open adec_started connection public_codec hdmi_type hz channels port
dsp_owner dsp_uid output_mask mix graph dsp_started dsp_codec dsp_mode drop
es_type es_in irq speed original_format original_bypass decoder_uid data_drop_mode output_drop""".split()
SESSION = ("phase epoch adec uid begin_ms last_ms frames es_in irq decoder_uid "
           "event_seq event_ms last_observed candidate checked_ms").split()
PLAN = "action reason route_codec bypass mix dsp_codec dsp_mode data_drop_mode".split()
MEM = 0x6000000
STATE, VIEW, RESULT, PACKET, EXIT = (MEM + q for q in (0, 256, 512, 4096, 65536))


def synthetic(index=1, **updates):
    """Explicitly hypothetical armed facts. Historical observations never imply these."""
    r = dict.fromkeys(SAMPLE, 0)
    r.update(flags=FLAGS, epoch=1, clock_ms=100, observed_ms=100,
             adec=index, selected_adec=index, dsp_owner=index,
             dsp_uid=(0x21d0001 if index == 0 else 0x21c0003), source_frames=512,
             adec_open=1, connection=8, public_codec=48, hdmi_type=4, hz=48000,
             channels=2, port=3, output_mask=0x20, drop=1, mix=1, speed=1000,
             decoder_uid=0 if updates.get("event",DECODER)==DECODER else 0x700+index,
             data_drop_mode=1, output_drop=1)
    r.update(updates)
    return r


def words(vm, loc, names):
    values = struct.unpack("<%dI" % len(names), vm.mem_read(loc, 4*len(names)))
    return dict(zip(names, values))


class Policy:
    entry = "c5_step"
    def __init__(self, elf):
        f = ELFFile(io.BytesIO(elf))
        check(f['e_type'] == "ET_EXEC" and f['e_machine'] == "EM_AARCH64" and
              f.little_endian and f.elfclass == 64, "wrong policy build")
        sym = list(f.get_section_by_name('.symtab').iter_symbols())
        check(not any(s.name and s['st_shndx'] == 'SHN_UNDEF' for s in sym), "external imports")
        self.func = {s.name:s['st_value'] for s in sym if s['st_info']['type'] == 'STT_FUNC'}
        check(f['e_entry'] == self.func[self.entry], "entry")
        self.vm = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        pages = set()
        for section in f.iter_sections():
            if section["sh_flags"] & 2 and section["sh_size"]:
                start, n = section["sh_addr"], section["sh_size"]
                check(0 < start < start + n < MEM and n <= 65536, "ELF section bounds")
                for page in range(start & ~4095, start + n, 4096):
                    if page not in pages:
                        self.vm.mem_map(page, 4096)
                        pages.add(page)
                self.vm.mem_write(start, section.data())
        self.vm.mem_map(MEM, 65536)
        self.reset()

    def reset(self):
        self.vm.mem_write(STATE, bytes(4*len(SESSION)))

    @property
    def state(self):
        return words(self.vm, STATE, SESSION)

    def _run(self, name, *args):
        u = self.vm
        u.reg_write(SP, EXIT - 16)
        u.reg_write(LR, EXIT)
        for i, arg in enumerate(args):
            u.reg_write(X0 + i, arg)
        u.emu_start(self.func[name], EXIT, count=30000)
        check(u.reg_read(PC) == EXIT and u.reg_read(SP) == EXIT - 16, name + " runaway")
        return u.reg_read(X0) & 0xffffffff

    def packet_ok(self, data):
        check(len(data) < 16384, "burst too large")
        self.vm.mem_write(PACKET, data)
        return self._run('c5_core_packet', PACKET, len(data))

    def status_allowed(self, output, event):
        return self._run("c5_status_allowed", STATE, output, event)

    def poll(self, now):
        return Action(self._run("c5_poll", STATE, now))

    def step(self, view, packet):
        check(view.keys() == set(SAMPLE) and len(packet) < 16384, "bad request")
        self.vm.mem_write(VIEW, struct.pack("<%dI" % len(SAMPLE), *(view[k] for k in SAMPLE)))
        self.vm.mem_write(RESULT, b"\xff" * (4*len(PLAN)))
        self.vm.mem_write(PACKET, packet)
        ret = self._run('c5_step', STATE, VIEW, RESULT, PACKET, len(packet))
        p = words(self.vm, RESULT, PLAN)
        check(p["action"] == ret, "plan mismatch")
        p["action"] = Action(ret)
        return p
