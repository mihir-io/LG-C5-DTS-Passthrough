"""Exact offline identification. No address is a loadable target."""
import io
import json
import zlib

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
from elftools.elf.elffile import ELFFile

from firmware import HERE, IMAGE, MODULE, check, sha256
from lg_audio import LINK, STOP, word_at

PINS = {
    "C5-33.31.69-evidence.json":"1670ca522bca090326727c798d7f1d4811575560d1af8a1c85d6900fa702477b",
    "C5-Stage-2-evidence.json":"ee39e4df527a7636e150d18ce65c9f4ee309e894c20300c5888a02071e2958db",
    "Stage2-core/measurements.csv":"37faad321b4aaf53ba72be8b35477df62c3eaf698ebede4bf14f4a3fd672cca2",
}
# Verify instructions at the decisions themselves as well as function prologues.
FLOW = {
    0xc4620c:"bl #0xc698a0", 0xc46210:"tst w0, #0xff",
    0xc46298:"bl #0xc1f350", 0xc47a00:"sub w24, w19, #5",
    0xc478d0:"bl #0xc1bda4", 0xc45c94:"bl #0xc1c910",
    0xc1cb84:"bl #0xc06c20", 0xc1cc24:"bl #0xc06c20",
    0xc52904:"mov w0, #0x20", 0xc4dd5c:"bl #0xc2c220",
    0xc4dd70:"bl #0xc17a60", 0xc4ddd4:"bl #0xc191f0",
    0xc2be10:"bl #0xc2b684", 0xc2b70c:"bl #0xc6e1d4", 0xc2b744:"bl #0xc6e1d4",
    0xc1f4cc:"bl #0xc06c20", 0xc1f4e0:"bl #0xc06e44", 0xc20014:"bl #0xc06c20",
    0xc1b844:"bl #0xc06c20", 0xc1b858:"bl #0xc06c20", 0xc1b924:"bl #0xc06c20",
    0xc46cbc:"bl #0xc1bad0", 0xc46cc8:"bl #0xc1b810", 0xc1bbb8:"bl #0xc06c20",
}


OUTPUT_FLOW = {
    0xc2bd8c:"cmp w6, #4", 0xc2bdcc:"str wzr, [x19, #0x44]",
    0xc2be4c:"ldr x7, [x2, x4, lsl #3]", 0xc2bea8:"mov w3, w26",
    0xc2beb4:"cbnz w6, #0xc2bdec", 0xc2bedc:"bl #0xc6dd90",
    0xc2b6f0:"bl #0xc6e510", 0xc2b6fc:"bl #0xc6e684",
    0xc2b710:"mov w0, #0", 0xc2b714:"bl #0xc6e510",
    0xc6e204:"str w19, [x3, #0x44]", 0xc6e208:"str w1, [x20, #0x68]",
    0xc6e23c:"cbnz w19, #0xc6e33c", 0xc6e3ac:"orr w0, w0, #2",
    0xc6e3b0:"str w0, [x7]", 0xc6e3b4:"str w0, [x4, #0x10]",
    0xc6e53c:"orr w5, w0, #0x40000", 0xc6e54c:"str w0, [x3, #0x10]",
    0xc6e550:"str w0, [x2, #0x20]",
}


def captured(name):
    data = (HERE.parent / name).read_bytes().replace(b"\r\n", b"\n")
    check(sha256(data).hexdigest() == PINS[name], name + " changed")
    return data.decode("utf-8")


def label(image, pos):
    start = word_at(image, pos, 8) - LINK
    check(0 < start < len(image)-32, "name outside image")
    return image[start:start+32].split(b'\0')[0].decode('ascii')


def verify(image, mod):
    ref = json.loads(captured("C5-33.31.69-evidence.json"))
    check(len(image)==ref["raw_kernel_bytes"] and sha256(image).hexdigest()==IMAGE==ref["raw_kernel_sha256"],
          "full kernel image")
    check(sha256(mod).hexdigest()==MODULE==ref["stock_ELF_sha256"]["aspectratiodrv.ko"], "stock module")
    note = bytes.fromhex("040000001400000003000000474e5500"+ref["GNU_build_id"])
    check(image.count(note)==1, "GNU build ID")
    mark = image.index(b"IKCFG_ST") + 8
    config = zlib.decompress(image[mark:], 31)
    check(sha256(config).hexdigest()==ref["kernel_config_sha256"], "embedded kernel config")
    for name, fp in ref["C5_stock_audio_symbols_offline"].items():
        a = int(fp["raw_file_offset"],16)
        check(sha256(image[a:a+64]).hexdigest()==fp["first_64_bytes_sha256"], name)
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    for loc, expected in {**FLOW,**OUTPUT_FLOW}.items():
        ins = next(md.disasm(image[loc:loc+4],loc))
        check(ins.mnemonic+" "+ins.op_str==expected, f"audio branch {loc:x}")
    public = {word_at(image, k):label(image,k+8) for k in range(0x14c4920,0x14c4920+25*16,16)}
    for code in range(48,54):
        check([public[code], image[0x14c48b0+code-1]] == ref["stock_analysis"]["DTS_public_enum"][str(code)],
              "DTS enum")
    check(label(image,0x226f728+8*8)=="HDMI_PORT3" and label(image,0x14c1360+3*8)=="ARC", "port labels")
    check(label(image,0x14c4dd8)=="Adec Stop" and word_at(image,0x14c4e00,8)-LINK==STOP,
          "ALSA stop control")
    names = [label(image,0x14c13d8+i*8) for i in range(6)]
    check(names==["pcm","ac3","eac3","aac","mat","???"], "status names")
    internal = {word_at(image,k):label(image,k+8) for k in range(0x14c0318,0x14c0318+22*16,16)}
    check(internal[2]=="AC3" and internal[17]=="OPUS" and
          not any("DTS" in value for value in internal.values()), "internal codec names")
    elf = ELFFile(io.BytesIO(mod))
    check(elf["e_machine"]=="EM_AARCH64" and elf["e_type"]=="ET_REL", "module architecture")
    abi = ref["abi_observations"]
    size = elf.get_section_by_name(".gnu.linkonce.this_module")["sh_size"]
    check(size == int(abi["module_struct_size_hex"],16), "module size")
    check(("vermagic="+abi["vermagic"]).encode() in elf.get_section_by_name(".modinfo").data().split(b'\0'), "vermagic")
    rel = elf.get_section_by_name(".rela.gnu.linkonce.this_module")
    sym = elf.get_section(rel["sh_link"])
    reloc = {sym.get_symbol(r["r_info_sym"]).name:r["r_offset"] for r in rel.iter_relocations()}
    check(reloc == {"init_module":336, "cleanup_module":824}, "module ABI")
    return {"model":ref["model"], "firmware":ref["firmware"], "build_id":ref["GNU_build_id"],
            "kernel_sha256":IMAGE, "kernel_bytes":len(image), "stock_module_sha256":MODULE,
            "stock_struct_module_bytes":size, "module_relocations":reloc, "vermagic":abi["vermagic"],
            "config_sha256":ref["kernel_config_sha256"], "function_fingerprints":len(ref["C5_stock_audio_symbols_offline"]),
            "audio_instructions":len(FLOW)+len(OUTPUT_FLOW), "status_labels":names,
            "decoder_names":internal,
            "source":"Local kernel and stock module. No module was built or loaded."}
