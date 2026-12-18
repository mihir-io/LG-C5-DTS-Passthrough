"""Rebuild two offline-only C5 Linux/AArch64 processes using the checked toolchain."""
from hashlib import sha256
import subprocess

import validate as base
from firmware import HERE, check

BURST = "a16a11cdf9eb940e2893012883735a242365adbb5d0573e5fb9fb925a34766a8"


def build(*, native_lab=False):
    zig,version,env=base.toolchain()
    check(len(base.CORE)==2048 and sha256(base.CORE).hexdigest()==BURST
          and base.DTS==base.CORE*750, "unexpected silent IEC fixture")
    header="static const unsigned char silent[2048]={"+",".join(map(str,base.CORE))+"};\n"
    (base.BUILD/"silent.h").write_text(header,encoding="ascii")
    out={}
    for name,files in (("watch",["core.c","output.c"]),("stop",[])):
        dest=("build/lab-" if native_lab else "build/c5-")+name+".elf"
        target="x86_64-linux-musl" if native_lab else "aarch64-linux-musl"
        command=["cc","-target",target,"-std=c11","-O2","-static",
                 "-Wall","-Wextra","-Werror","-fno-pie","-Wl,-z,noexecstack",
                 "-o",dest,"device_io.c","device_"+name+".c",*files]
        subprocess.run([zig,*command],cwd=HERE,env=env,check=True)
        out[name]=dict(compiler=version,args=command,
                       sha256=sha256((HERE/dest).read_bytes()).hexdigest())
    return out


if __name__=="__main__":
    print(build())
