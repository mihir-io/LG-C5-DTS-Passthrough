"""Read two independent C5 audio status file descriptions.
Collect timings and sleep labels only for this script's two reader threads.
"""
import os
import time
import json
import threading

now=time.monotonic_ns
def check(ok):
    if not ok:
        raise ValueError("diagnostic precondition changed")

def status():
    with open("/proc/lgtv-driver/audio/hdmi") as f:
        check(set(f.read().splitlines())>={"HDMIConnected=1","Codec=PCM","SamplingRate=48000"})
    with open("/proc/lgtv-driver/audio/sndout") as f:
        line=f.read().split("[EARC]")[1].split("[BLUETOOTH]")[0]
    check("EArcOnOff=On" in line and "Codec_type=1" in line)
    return int(line.split("Underflow=")[1].splitlines()[0])
with open("/sys/kernel/notes","rb") as f:
    check(bytes.fromhex("516afa55cb3c61ad6c075d288439df6573ad267e") in f.read())
result={"underflow_before":status(),"us":[],"labels":[]}
count=10
ready=threading.Barrier(3,timeout=1)
done=threading.Barrier(3,timeout=1)
readers=[0,0]
pairs=[None,None]

def run(i):
    readers[i]=threading.get_native_id()
    for n in range(count):
        fd=os.open("/proc/lgtv-driver/audio/sndout",os.O_RDONLY)
        try:
            ready.wait()
            start=now()
            v=os.read(fd,8192)
            finish=now()
            check(b"EArcOnOff=On" in v and b"OutputCodec=Pass-Through" in v and b"ConnectedAdec=1" in v)
            pairs[i]=(start,finish)
        finally:
            os.close(fd)
        done.wait()

jobs=[threading.Thread(target=run,args=(i,),daemon=True) for i in range(2)]
for job in jobs:job.start()
while not all(readers):
    time.sleep(.001)
labels=[os.open("/proc/self/task/"+str(t)+"/wchan",os.O_RDONLY) for t in readers]
for n in range(count):
    t=now()
    ready.wait()
    seen=[]
    for i in range(4):
        row=[]
        for k in labels:
            label=os.pread(k,80,0).strip().decode()
            if label not in ("send_command_sync","aimc_get_property","schedule_timeout","wait_woken",
                             "0","mutex_lock","__mutex_lock","do_futex","futex_wait_queue_me","futex_wait"):
                label="other"
            row.append(label)
        seen.append(row)
    done.wait()
    zero=min(s[0] for s in pairs)
    result["us"].append([(x-zero)//1000 for e in pairs for x in e])
    result["labels"].append(seen)
    time.sleep(.07)
for fd in labels:os.close(fd)
for job in jobs:job.join(.5)
result["underflow_after"]=status()
print(json.dumps(result))
