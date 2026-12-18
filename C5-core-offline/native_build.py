"""Build the all-Rust C5 executable on the designated builder. Keep v1 reports immutable."""
import rust_build as build
from pathlib import Path
import sys

def setup():
    build.DIR="c5-audio/supervisor-native"
    build.OUT=build.HERE/"build"/"native"
    build.ARM=build.OUT/"c5-supervisor"
    build.FILES=("Cargo.toml",*(p.relative_to(build.SRC).as_posix()
        for p in sorted((build.SRC/"src").rglob("*.rs"))))
    return build
setup()

def test():
    import rust_replay, rust_faults
    rust_replay.run()
    rust_faults.run()

if __name__=="__main__":
    if "--test-only" not in sys.argv:
        build.subprocess.run(["ssh","-T","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes",
            "-o","ConnectTimeout=8",build.HOST,"mkdir -p c5-audio/supervisor-native/src"],
            check=True,timeout=18)
        build.build()
    if "--build-only" not in sys.argv:
        test()
