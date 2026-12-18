"""Independent PC-side supervisor test. No subprocess has a device interface."""
from pathlib import Path
from queue import Queue, Empty, Full
import subprocess
import sys
from threading import Event, Thread
import time

from firmware import check

CONTROLLER = Path(__file__).with_name("controller_fixture.py")


def exercise(guard, scenario):
    """Run Guard in the supervising process. The test child can only report progress."""
    check(scenario in ("stop","exit","partial","old","duplicate","deadline"),"test name")
    inbox = Queue(maxsize=16)
    overflow = Event()
    child = subprocess.Popen([sys.executable,"-I","-B","-u",str(CONTROLLER),scenario],
                             stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    def receive():
        # A half-written line must never block polling or recovery.
        while True:
            line = child.stdout.readline(80)
            try:
                inbox.put_nowait((time.monotonic_ns(),line))
            except Full:
                overflow.set()
            if not line:
                return

    reader = Thread(target=receive,daemon=True)
    reader.start()
    try:
        check(inbox.get(timeout=5)[1] in (b"ready\n", b"ready\r\n"),"controller handshake")
        zero = time.monotonic_ns()

        def ms():
            return (time.monotonic_ns()-zero)//1_000_000

        guard.arm(0)
        epoch = guard.owner.epoch
        child.stdin.write(f"{epoch}\n".encode("ascii"))
        child.stdin.flush()
        sequence = 0
        while guard.state=="active":
            if guard.poll(ms())!="active":
                break
            if overflow.is_set():
                guard.recover("overflow")
                break
            try:
                received, raw = inbox.get(timeout=0.02)
            except Empty:
                if child.poll() is not None:
                    guard.recover("controller-exit")
                continue
            if not raw:
                guard.recover("controller-exit")
                break
            fields = raw.split()
            if (not raw.endswith(b"\n") or len(raw)>=80 or len(fields)!=3
                    or not fields[0].isdigit() or not fields[1].isdigit()
                    or (fields[2]!=b"stop" and not fields[2].isdigit())
                    or int(fields[0])!=epoch or int(fields[1])!=sequence+1
                    or time.monotonic_ns()-received>250_000_000):
                guard.recover("invalid-message")
                break
            if fields[2]==b"stop":
                guard.recover("requested")
                break
            sequence += 1
            frames = int(fields[2])
            if not 0<frames<=384000:
                guard.recover("invalid-counter")
                break
            # The only child data is the synthetic source counter. The test
            # supervisor supplies separate deterministic DSP/interrupt inputs.
            guard.progress(ms(),frames,sequence*2048,sequence)
        elapsed = ms()
        live = child.poll() is None
        if scenario=="exit":
            check(child.wait(timeout=2)==19, "expected test controller loss")
            live = False
        return dict(reason=guard.reason, final=guard.state, elapsed_ms=elapsed,
                    controller_alive_at_recovery=live, messages=sequence)
    finally:
        # Never make successful child cleanup a prerequisite for audio rollback.
        try:
            if guard.state in ("active","arming"):
                guard.recover("supervisor-error")
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.terminate()  # Only our disposable, local test fixture.
                child.wait(timeout=3)
            reader.join(timeout=2)
            child.stdout.close()
            check(not reader.is_alive(),"test reader still active")
