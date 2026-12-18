"""Stock TrueHD with no switch. The TV program has no setter or launch capability."""
from advert_read import base,OUT,ssh,sys,json,check,stamp,subprocess
from advert_movie import leave_plex
from core_peer import shell,BASE
from mat_activity import sample,status,nhk
from mat_onn import moving
from switch_onn import sample as fast_sample
import time,threading,re
CONTROL=r'''
def stationary():
    system_check()
    r=dict(before=snapshot_hdmi(),samples=[],links=[],events=[])
    require(r["before"]["absent"] and r["before"]["front"]=="com.webos.app.hdmi1","unexpected input")
    begin=CLOCK()
    last=0
    started=None
    while True:
        row=read_state()
        h=values("hdmi")
        r["samples"].append([row,h.get("AudioData"),h.get("N"),h.get("CTS")])
        if started is None and row[1:6]==["MAT","192000","HDMI_PORT3","1","TRUEHD"] and row[7:11]==["0","On","0","6"]:
            started=row[0]
            r["start"]=started
        if CLOCK()-last>1050000:
            last=CLOCK()
            a=luna_audio("getARCState")
            r["links"].append([last,a.get("arcActivation"),a.get("audioDeviceType"),edid_digest(1),foreground()])
            data=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=1).decode("ascii","replace")
            for line in data.splitlines():
                m=re.match(r"^\[\s*(\d+)\.(\d{6})\].*_cb_output_status\s+\d+: ARC (\w+) (\d+) ch .*?(\d+) Hz",line,re.I)
                if m:
                    at=int(m[1])*1000000+int(m[2])
                    item=[at,m[3],int(m[4]),int(m[5])]
                    if at>=begin and item not in r["events"]:r["events"].append(item)
        if started and CLOCK()-started>=70000000:break
        if not started and CLOCK()-begin>17000000:break
        time.sleep(.17)
    r["after"]=snapshot_hdmi()
    return r
print(json.dumps(stationary()))
'''

def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"name")
    path=OUT/("control-"+tag+".json")
    check(not path.exists(),"duplicate")
    code=(base()+CONTROL).encode("ascii")
    compile(code,"<observe>","exec")
    v=sample()
    check(v["plex"] and not v["active"] and v["state"]!="PLAYING" and v["hdmi"]=="stock" and
          status()["formats"]==BASE["formats"],"selection")
    r=dict(utc=stamp(),source=[],errors=[])
    stop=threading.Event()
    def monitor():
        while not stop.is_set():
            try:r["source"].append(fast_sample())
            except Exception as exc:r["errors"].append(type(exc).__name__)
            stop.wait(.22)
    p=subprocess.Popen(ssh(pipe,pin),stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    job=threading.Thread(target=monitor,daemon=True)
    job.start()
    try:
        p.stdin.write(code)
        p.stdin.close()
        p.stdin=None
        time.sleep(1.5)
        check(p.poll() is None and "com.plexapp.android/" in shell("dumpsys window | grep mCurrentFocus="),"ready")
        shell("input keyevent KEYCODE_DPAD_CENTER")
        r["tv"]=json.loads(p.communicate(timeout=105)[0])
        r["exit"]=p.returncode
    finally:
        stop.set()
        job.join(7)
        with path.open("x") as f:json.dump(r,f,indent=2)
        leave_plex()
        nhk()
        time.sleep(1.8)
        r.update(app=status(),frames=moving("nhk"),final=sample())
        path.write_text(json.dumps(r,indent=2))
    t=r["tv"]
    print("TV events",[[round((at-t.get("start",at))/1e6,3),k,n,hz] for at,k,n,hz in t["events"]])
    print("Initial MAT",t.get("start"),"final",t["after"]["row"],"observations",len(r["source"]),"errors",r["errors"])
    print(r["app"],r["frames"],r["final"])
if __name__=="__main__":run(*sys.argv[1:])
