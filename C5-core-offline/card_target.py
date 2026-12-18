"""Offline C5 sound-driver and module checks. Nothing here loads an ELF."""
from hashlib import sha1,sha256
from io import BytesIO
import json
from capstone import Cs,CS_ARCH_ARM64,CS_MODE_LITTLE_ENDIAN
from elftools.elf.elffile import ELFFile
from firmware import HERE,INPUTS,load,check,IMAGE,MODULE
from target import verify,label
from dts_readiness import export_table
from lg_audio import LINK,word_at
from compare_card import sources,ROOT,REF

AUDIO_FILE="63b4cca45ce12e704c24d754469bd2841dcc4cbec59432fe7d11c8e61677df55"
CLI_FILE="709777ec9a690b58cea9b0273101503dc94aa3498ba94c8eb72f0bbf37355df9"
IMPLEMENTATION="cdc0d2f82b5b052c38a6707bf8c2f4592a80ded18e4f458a6c059cb0dac89f18"
NATIVE="6fe049d0a2593858e7dd42f3331da4c5f251247f7a74636d9516adcb4ad3ef96"
BUILD=HERE/"build/c5-card"
def read(name):
    return json.loads((BUILD/name).read_text(encoding="ascii"))

def pinned(folder,name,expected):
    data=(folder/name).read_bytes()
    check(sha256(data).hexdigest()==expected,"file mismatch "+name)
    return data

def inspect():
    img,ref=load()
    target=verify(img,ref)
    exports=export_table(img)
    decoder=read("decoder.json")
    card=read("capture.json")
    stock=read("stock.json")
    comp=read("compare.json")
    check(card["build"]==stock["build"]==decoder["build"]==target["build_id"],"build change")
    check(sha256((BUILD/"compare.log").read_text().encode()).hexdigest()==comp["log_sha256_lf"]
        and comp["revision"]==REF and comp["kernel"]==IMAGE,"comparison")
    log=(BUILD/"compare.log").read_text()
    check(all(x in log for x in ("every derived value equals the oracle","HDMI set equals the oracle",
          "DTS core: codec 5 accepts on the matched slot started on 48","RESULT: all checks passed"))
          and not any(x.startswith(("FAIL","REFUSE")) for x in log.splitlines()),"test result")
    sources()
    blob=pinned(ROOT,"earc-audio.elf-data",AUDIO_FILE)
    check(sha1(b"blob 118208\0"+blob).hexdigest()=="a1ac9786d7b6dc232c02deaac3878eb1e1739d41","git identity")
    cli=pinned(ROOT,"audio-control.txt",CLI_FILE)
    implementation=pinned(ROOT,"audio-implementation.txt",IMPLEMENTATION)
    check(b'options="mode=0"' in cli and b"want_mode=0" in cli and
          b"audit complete; unloading" in implementation and b"return -125;" in implementation,
          "audit defaults")
    f=ELFFile(BytesIO(blob))
    sym=f.get_section_by_name(".symtab")
    check(f["e_machine"]=="EM_AARCH64" and f["e_type"]=="ET_REL","family")
    check(f.get_section_by_name(".gnu.linkonce.this_module")["sh_size"]==
          target["stock_struct_module_bytes"]==896,"module layout")
    rela=f.get_section_by_name(".rela.gnu.linkonce.this_module")
    check({sym.get_symbol(r["r_info_sym"]).name:r["r_offset"] for r in rela.iter_relocations()}
           ==target["module_relocations"],"module entry and cleanup")
    check(("vermagic="+target["vermagic"]).encode() in
          f.get_section_by_name(".modinfo").data().split(b"\0"),"vermagic")
    required={s.name for s in sym.iter_symbols() if s["st_shndx"]=="SHN_UNDEF" and s.name}
    check(len(required)==17 and required<=exports.keys(),"imports")
    for m in stock["stock"]:
        check(m["size"]==896 and m["entries"]==target["module_relocations"] and
              m["vermagic"]==target["vermagic"],"stock module layout")
    check(any(m["sha256"]==MODULE for m in stock["stock"]),"reference stock module")
    md=Cs(CS_ARCH_ARM64,CS_MODE_LITTLE_ENDIAN)
    def instruction(raw,i):
        x,=md.disasm(raw[i:i+4],i)
        return (x.mnemonic+" "+x.op_str).strip()
    # Check the actual prebuilt. Do not infer its default from a README.
    mode,=sym.get_symbol_by_name("mode")
    check(mode["st_size"]==4 and f.get_section(mode["st_shndx"]).name==".bss","mode default")
    text=f.get_section_by_name(".text").data()
    rel={r["r_offset"]:(sym.get_symbol(r["r_info_sym"]),r["r_addend"])
         for r in f.get_section_by_name(".rela.text").iter_relocations()}
    for off in (0x7a1c,0x7a20):
        sec,delta=rel[off]
        check(sec["st_shndx"]==mode["st_shndx"] and delta+8==mode["st_value"],"mode reference")
    for off,op in {0x7a1c:"adrp x19, #0x7000",0x8bdc:"ldr w28, [x19, #8]",
        0x8be0:"cbz w28, #0x979c",0x9944:"mov w0, #1",0x9a1c:"mov w21, #-0x7d",
        0x8c0c:"mov w0, w21",0x8c2c:"ret"}.items():
        check(instruction(text,off)==op,"diagnostic branch")
    sec,delta=rel[0x9a18]
    check(f.get_section(sec["st_shndx"]).data()[delta+2:].startswith(b"earc_route: audit complete; unloading")
          and rel[0x9a24][0].name=="printk","audit report")
    # Walk both sides of every conditional branch after mode zero has been
    # selected. This is an intraprocedural check, not a guarantee for callees.
    todo=[0x979c]
    seen=set()
    imports=set()
    exits=set()
    while todo:
        at=todo.pop()
        if at in seen:continue
        seen.add(at)
        check(0x7a00<=at<0xa1f0,"unexpected code range")
        op,=md.disasm(text[at:at+4],at)
        if op.mnemonic=="ret":
            exits.add(at)
            continue
        check(op.mnemonic!="br","indirect jump")
        if op.mnemonic=="bl" and at in rel:imports.add(rel[at][0].name)
        if op.mnemonic in ("b","cbz","cbnz","tbz","tbnz") or op.mnemonic.startswith("b."):
            todo.append(int(op.op_str.rsplit("#",1)[-1],0))
        if op.mnemonic!="b":todo.append(at+4)
    check({0x9a1c,0x9a24}<=seen and len(exits)==1 and imports=={"printk","mutex_lock","mutex_unlock"}
          and 0x8be8 not in seen,"audit branch calls")
    # Reconcile real mixer control IDs with the C5 local replay entry points.
    from c5_link import BIND
    labels={}
    addresses=[0x14c4d38,0x14c4d88,0x14c4dd8,0x14c5198,0x14c8170,0x14c8490,0x14c84e0]
    pairs={}
    for num,pos in zip((20,21,22,34,81,91,92),addresses):
        labels[str(num)]=label(img,pos)
        pairs[num]=[word_at(img,pos+n,8)-LINK for n in (32,40)]
    check(tuple(pairs[81]+pairs[92]+pairs[22])==BIND[:6],"stock control callbacks")
    check(pairs[34][0]==0xc43a00 and pairs[20][1]==0xc46140,"info and codec control")
    pins={0xc43ab8:"bl #0xc1e930",0xc1e93c:"ldp x4, x5, [x2, #0x40]",
        0xc1f4d0:"ldr w0, [x21, #0x20]",0xc1f4e0:"bl #0xc06e44",
        0xc1f4ec:"str w0, [x21, #0x24]",0xc20110:"ldr w0, [x0, #0x24]",
        0xc20118:"cset w0, ne",0xc4808c:"bl #0xc1e180",0xc48098:"bl #0xc15e74",
        0xc480a4:"bl #0xc1e1a0",0xc15f0c:"ldr x19, [x19, #0x58]",
        0xc698a0:"mov w0, #0",0xc698a4:"ret"}
    for off,op in pins.items():check(instruction(img,off)==op,"driver "+hex(off))
    check(img.startswith(b"decoder-uid\0",0x17b9268) and
          exports["bm_get_block_info_by_index"]==0xc15e74,"decoder labels")
    return dict(kernel=IMAGE,stock_module=MODULE,release=stock["release"],digest=AUDIO_FILE,
          revision=REF,upstream_script=CLI_FILE,upstream_source=IMPLEMENTATION,
          vermagic=target["vermagic"],entry=target["module_relocations"],imports=len(required),
          controls=labels,callback_pairs=3,audit_exit=-125,audit_branches_checked=len(seen),
          audit_direct_imports=sorted(imports),status=target["status_labels"],
          audio_libraries={p.name:sha256(p.read_bytes()).hexdigest()
                           for p in sorted((INPUTS/"audiolibs").glob("*.so*"))})
if __name__=="__main__":
    print(inspect())
