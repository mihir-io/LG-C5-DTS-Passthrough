"""Run the upstream host-only LG audio test against this PC's pinned C5 file.
The disposable test directory holds only the function labels consumed by that
test and unnamed boundaries. No TV connection, module, loader or live symbols.
"""
from hashlib import sha256
import json
from pathlib import Path
import re
from struct import unpack_from
import subprocess
from tempfile import TemporaryDirectory
from firmware import HERE,INPUTS,IMAGE,check

REF="4b9600967c06296179ea2e01d4531a0b77dd633c"
FILES={
    "test/aud-hal/decode.c":"fa3ece255a66d309eb349062e95af78dc136dd01f94cf97596019ccae1da5449",
    "target/aud-hal/earc_decode.h":"01627fd836b20c29b49f0c6c420b62d3c6a7f363702f9aad15071dd9e7086b77",
    "target/aud-hal/earc_hdmi.h":"a9b7cc12f3f003380e09b3ccca6089e3a09d30056cdb2e8acb14768a9b5c1e90",
    "target/aud-hal/earc_probe.h":"16f3b19b95b21477d3d9feadb7de128886ee4ec03d4333c7f257d88dd0148955",
}
ROOT=INPUTS/"earc-test"
EXE=HERE/"build/c5-audio-compare.exe"
def sources():
    out={}
    for name,digest in FILES.items():
        content=(ROOT/name).read_bytes()
        check(sha256(content).hexdigest()==digest,name)
        out[name]=content.decode("utf8")
    return out

def build():
    import validate
    sources()
    cc,version,env=validate.toolchain()
    args=["cc","-std=c99","-D_POSIX_C_SOURCE=200809L","-Dstrtok_r=strtok_s","-O2",
          "-Wall","-Wextra","-o","build/c5-audio-compare.exe","inputs/earc-test/test/aud-hal/decode.c"]
    subprocess.run([cc,*args],cwd=HERE,env=env,check=True)
    return version

def compare():
    src=sources()
    data=(INPUTS/"kernel.bin").read_bytes()
    check(sha256(data).hexdigest()==IMAGE,"C5 kernel required")
    check(src["test/aud-hal/decode.c"].count('{"'+IMAGE+'", "C5 33.31.68"')==2,"two C5 references")
    names={"_stext","_etext"}
    for text in src.values():
        names.update(re.findall(r"^\s+X\((\w+), [01]\)",text,re.M))
    check(30<len(names)<70 and "audio_hal_earc_set_mute" in names,"audio test names")
    # Only this exact file. Use its embedded link-time debug index so no data
    # about relocated addresses on a running system is needed or retained.
    base,count=unpack_from("<QI",data,0x1549f30)
    check(count==57468 and base==0xffffffc010088000,"index")
    offsets=unpack_from("<57468I",data,0x1511d40)
    check(list(offsets)==sorted(offsets),"order")
    tokens=data[0x1606cc8:0x16074c8].split(b"\0")[:256]
    pos=0x1549f40
    lines=[]
    for i in range(count):
        n=data[pos]
        s=b"".join(tokens[j] for j in data[pos+1:pos+1+n]).decode("ascii")
        pos+=1+n
        if s[1:] not in names:continue
        lines.append("%016x %s %s"%(base+offsets[i],s[0],s[1:]))
        j=i+1
        while j<count and offsets[j]==offsets[i]:j+=1
        if j<count:lines.append("%016x t _end_of_test_function"%(base+offsets[j]))
    check(pos==0x160693f and len(lines)>60,"test function labels")
    with TemporaryDirectory(dir=HERE/"build",prefix="card-compare-") as path:
        root=Path(path)
        (root/"kernel.bin").write_bytes(data)
        (root/"kallsyms.txt").write_bytes(("\n".join(lines)+"\n").encode("ascii"))
        p=subprocess.run([str(EXE),"--kernel",IMAGE,"."],cwd=root,timeout=45,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    log=p.stdout
    check(not root.exists(),"test directory cleanup")
    (HERE/"build/c5-card/compare.log").write_text(log)
    print("\n".join(s for s in log.splitlines() if s.startswith(("FAIL","SKIP","REFUSE","RESULT")))[:1200])
    check(p.returncode==0 and "RESULT: all checks passed" in log and
          not re.search("^(FAIL|REFUSE)",log,re.M),"audio host comparison")
    return dict(revision=REF,sources=FILES,kernel=IMAGE,oracle="C5 33.31.68",
                pass_lines=len(re.findall("^PASS",log,re.M)),result=log.splitlines()[-1],
                log_sha256_lf=sha256(log.encode()).hexdigest(),removed=True)

if __name__=="__main__":
    compiler=build()
    report=compare()
    report["compiler"]=compiler
    (HERE/"build/c5-card/compare.json").write_text(json.dumps(report,indent=2)+"\n")
    print("PC only",report["pass_lines"],"PASS lines")
