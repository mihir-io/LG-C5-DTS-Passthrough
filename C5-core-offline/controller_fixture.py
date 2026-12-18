"""Disposable playback stand-in. Only communicates with its test parent over pipes."""
import os
import sys
import time


def emit(text):
    print(text, flush=True)


def run(scenario):
    emit("ready")
    epoch = int(sys.stdin.readline())
    # One initial progress observation in every run.
    emit(f"{epoch} 1 1024")
    if scenario == "exit":
        os._exit(19)  # Deliberately skip finally blocks in this test child.
    elif scenario == "partial":
        sys.stdout.write(f"{epoch} 2 ")
        sys.stdout.flush()
    elif scenario == "duplicate":
        emit(f"{epoch} 1 1024")
    elif scenario == "old":
        emit(f"{epoch-1} 2 2048")
    elif scenario == "deadline":
        # Send advancing counters beyond the supervisor's absolute deadline.
        for i in range(2, 95):
            time.sleep(0.1)
            emit(f"{epoch} {i} {i*1024}")
    elif scenario == "stop":
        emit(f"{epoch} 2 stop")
    else:
        raise ValueError("unknown fixture")
    # The supervisor must finish recovery even with this process still alive.
    sys.stdin.readline()


if __name__ == "__main__":
    run(sys.argv[1])
