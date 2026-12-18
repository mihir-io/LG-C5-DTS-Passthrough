"""Reproducible native read-only audio connection. The original replay
sources remain hash pinned. Supply a static provider in the build tree
instead of the empty emulator table. No runtime relocation or code editing.
"""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from elftools.elf.elffile import ELFFile
import validate as base
from build_device import BURST
from firmware import HERE,check

DEST=HERE/"build"/"c5-card"
def digest(p):
    return sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest()

def prepare():
    DEST.mkdir(exist_ok=True,parents=True)
    data=json.loads((HERE/"dts-guard-results.json").read_text())
    files=("dts_guard.c","loss_link.c","blocked_link.c","driver_link.c",
           "hardware.c","output.c","core.c","core.h","hardware.h","device.h",
           "timeout_guard.h","peer_guard.c","output.h")
    for name in files:
        check(digest(HERE/name)==data["sha256_lf"][name],name)
    for name in (*files,"c5_card.inc","card_probe.c"):
        code=(HERE/name).read_text(encoding="ascii")
        if name=="driver_link.c":
            slot="const volatile struct stock_audio lab_audio={0};"
            check(code.count(slot)==1,"provider slot")
            code=code.replace(slot,'#include "c5_card.inc"')
        (DEST/name).write_text(code,encoding="ascii")
    check(sha256(base.CORE).hexdigest()==BURST and base.DTS==750*base.CORE,"reference burst")
    (DEST/"build").mkdir(exist_ok=True)
    (DEST/"build"/"silent.h").write_text("static const unsigned char silent[2048]={"+
        ",".join(map(str,base.CORE))+"};\n",encoding="ascii")
    return files

def build():
    files=prepare()
    cc,version,env=base.toolchain()
    cmd=["cc","-target","aarch64-linux-musl","-std=c11","-O2","-static",
         "-Wall","-Wextra","-Werror","-fno-pie","-Wl,-z,noexecstack",
         "-Wl,-u,c5_dts_bind","-o","c5-card","card_probe.c","hardware.c","output.c","core.c"]
    subprocess.run([cc,*cmd],cwd=DEST,env=env,check=True)
    blob=(DEST/"c5-card").read_bytes()
    f=ELFFile(BytesIO(blob))
    check(f["e_machine"]=="EM_AARCH64" and f["e_type"]=="ET_EXEC" and
          all(s["p_type"] not in ("PT_INTERP","PT_DYNAMIC") and s["p_flags"]&3!=3
              for s in f.iter_segments()),"image format")
    sym=f.get_section_by_name(".symtab")
    table,=sym.get_symbol_by_name("lab_audio")
    sec=f.get_section(table["st_shndx"])
    pos=table["st_value"]-sec["sh_addr"]
    tags=[]
    for j,fn in enumerate(("card_mute",None,"card_route",None,"card_stop",None,
                           "card_query",None,None)):
        val=int.from_bytes(sec.data()[pos+8*j:pos+8*j+8],"little")
        check(val==(sym.get_symbol_by_name(fn)[0]["st_value"] if fn else 0),"callback "+str(j))
        tags.append(fn)
    check(sym.get_symbol_by_name("c5_dts_bind") and len(blob)<2*1024*1024,"entry")
    meta=dict(sha256=sha256(blob).hexdigest(),length=len(blob),compiler=version,argv=cmd,
              callbacks=tags,files={s:digest(HERE/s) for s in (*files,"c5_card.inc",
                          "card_probe.c","build_card.py")})
    (DEST/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")
    print(meta["sha256"],len(blob),tags)
if __name__=="__main__":build()
