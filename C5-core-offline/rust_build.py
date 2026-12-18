"""Build only the small Rust crate on the user's Linux builder. Never send firmware or logs."""
from pathlib import Path
import subprocess, io, tarfile, hashlib, os, sys
HERE=Path(__file__).resolve().parent
SRC=HERE/"supervisor"
OUT=HERE/"build"/"rust"
TARGET="armv7-unknown-linux-musleabihf"
HOST=os.environ.get("C5_BUILDER","builder@192.0.2.202")
DIR="c5-audio/supervisor-r1"
ARM=OUT/"c5-supervisor"
FILES=("Cargo.toml","src/main.rs","src/arc.rs","src/earc.rs","src/output.rs","src/repair.rs","src/tests.rs")

def remote(cmd, data=b"",timeout=190):
    return subprocess.run(["ssh","-T","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes",
        "-o","ConnectTimeout=8",HOST,"set -eu; cd "+DIR+"; "+cmd],
        input=data,stdout=subprocess.PIPE,check=True,timeout=timeout).stdout

def fingerprint():
    h=hashlib.sha256()
    for name in (*FILES,"Cargo.lock"):
        if (SRC/name).exists():
            h.update(name.encode()+b"\0"+(SRC/name).read_bytes().replace(b"\r\n",b"\n"))
    return h.hexdigest()

def build():
    OUT.mkdir(exist_ok=True,parents=True)
    buf=io.BytesIO()
    files=[x for x in (*FILES,"Cargo.lock") if (SRC/x).is_file()]
    before=fingerprint()
    with tarfile.open(fileobj=buf,mode="w") as t:
        for path in files:
            t.add(SRC/path,arcname=path,recursive=False)
    locked="--locked" if "Cargo.lock" in files and "--update-lock" not in sys.argv else "--offline"
    remote("tar -xf -; cargo fmt; cargo clippy "+locked+" --all-targets -- -D warnings >&2; "
       "cargo test --locked >&2; export CARGO_TARGET_ARMV7_UNKNOWN_LINUX_MUSLEABIHF_LINKER=rust-lld; "
       "cargo build --locked --release --target "+TARGET+" >&2; cargo build --locked --release >&2; "
       "qemu-arm target/"+TARGET+"/release/c5-supervisor --replay </dev/null",buf.getvalue())
    names=list(dict.fromkeys([*files,"Cargo.lock"]))
    archive=remote("tar -cf - "+" ".join(names)+" target/"+TARGET+"/release/c5-supervisor")
    if fingerprint()!=before:
        raise ValueError("source changed during build")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        def fetch(name):
            m=tar.getmember(name)
            assert m.isfile() and m.size<4_000_000
            return tar.extractfile(m).read()
        binary=fetch("target/"+TARGET+"/release/c5-supervisor")
        if binary[:6]!=b"\x7fELF\x01\x01" or binary[18:20]!=b"\x28\0":
            raise ValueError("expected little-endian ARM32 ELF")
        for name in names:
            (SRC/name).write_bytes(fetch(name))
        ARM.write_bytes(binary)
    pin=hashlib.sha256(binary).hexdigest()
    assert remote("sha256sum target/"+TARGET+"/release/c5-supervisor").decode().split()[0]==pin
    (OUT/"build.txt").write_text(fingerprint()+" "+pin+"\n")
    print(len(binary),pin,flush=True)

def binary():
    b=ARM.read_bytes()
    if (OUT/"build.txt").read_text().split()!=[fingerprint(),hashlib.sha256(b).hexdigest()]:
        raise ValueError("rebuild required")
    return b

if __name__=="__main__":
    build()
