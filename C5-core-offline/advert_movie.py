"""Owner-operated, from a verified Plex Resume selection. No Android settings writes."""
from advert_live import program,safe_input,OUT,stamp,ssh,status,BASE,check,json,sys,time,re,threading,moving
from core_peer import start,shell
from mat_activity import sample,nhk
import queue

def television(pipe,pin,body):
    program_bytes=(body+'\nprint(json.dumps(["result",test_window()]),flush=True)\n').encode("ascii")
    cmd=ssh(pipe,pin)
    cmd[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(program_bytes))+"))'"
    p=start(cmd)
    q=queue.Queue()
    def thread():
        try:
            for line in p.stdout:q.put(json.loads(line))
        finally:q.put(["closed",None])
    threading.Thread(target=thread,daemon=True).start()
    p.stdin.write(program_bytes)
    p.stdin.flush()
    return p,q

def playing(x):
    return (x["plex"] and x["state"]=="PLAYING" and x["active"]==1 and x["hdmi"]=="trial"
        and len(x["outputs"])==1 and x["outputs"][0][:2]==["DOLBY_TRUEHD","48000"])

def leave_plex():
    a=sample()
    if a["plex"] and (a["state"] in ("PAUSED","PLAYING","BUFFERING") or a["active"]):
        shell("input keyevent KEYCODE_BACK")
        time.sleep(1.2)
    v=sample()
    check(v["active"]==0 and v["state"]!="PLAYING","source still active")
    if v["plex"]:
        shell("input keyevent KEYCODE_HOME")
        time.sleep(.8)
    check(status()["app"]=="home","home")

def observe_round(p,q,r):
    s=dict(onn=[],errors=[],utc=stamp())
    r["source"].append(s)
    s["onn"].append(sample())
    check(playing(s["onn"][0]),"direct TrueHD required")
    p.stdin.write(b"P")
    p.stdin.flush()
    until=time.monotonic()+59
    while q.empty() and time.monotonic()<until:
        try:s["onn"].append(sample())
        except Exception as exc:s["errors"].append(type(exc).__name__)
        time.sleep(.09)
    key,data=q.get(timeout=5)
    if key=="result":r["tv"]=data
    check(key=="round","switch ended early")
    s["finished"]=stamp()
    s["response"]=data
    print("Round",len(r["source"]),data,"Onn observations",len(s["onn"]),flush=True)
    return data["again"] and all(x["hdmi"]=="trial" for x in s["onn"]) and playing(s["onn"][-1])

def run(pipe,pin,tag,baseline="hdmi1",ports="22"):
    check(re.fullmatch(r"[a-z0-9-]+",tag),"name")
    dest=OUT/("movie-"+tag+".json")
    check(not dest.exists(),"duplicate")
    schedule=tuple(map(int,ports))
    body,old,new=program(1,"movie",baseline,schedule)
    first=sample()
    check(first["hdmi"]=="stock" and first["plex"] and not first["active"]
          and first["state"]!="PLAYING" and status()["formats"]==BASE["formats"],"Plex or settings")
    r=dict(utc=stamp(),before=first,source=[],errors=[],target=new,original=old)
    p,q=television(pipe,pin,body)
    released=False
    try:
        key,data=q.get(timeout=22)
        if key=="result":r["tv"]=data
        check(key=="ready","TV did not confirm new EDID")
        v=sample()
        check(v["plex"] and v["hdmi"]=="trial" and not v["active"] and v["state"]!="PLAYING","selected title")
        shell("input keyevent KEYCODE_DPAD_CENTER")
        time.sleep(3)
        for _ in range(9):
            v=sample()
            if playing(v):break
            time.sleep(.35)
        check(playing(v),"direct TrueHD did not start")
        time.sleep(1.75)
        r["started"]=v
        r["frames"]=moving("plex")
        check(0<r["frames"][0]<r["frames"][1],"video frames")
        for _ in schedule:
            if not observe_round(p,q,r):break
    except Exception as exc:r["errors"].append(str(exc)[:120])
    finally:
        try:
            leave_plex()
            released=True
        except Exception as exc:r["errors"].append("exit "+str(exc)[:100])
        try:
            if p.poll() is None:
                p.stdin.write(b"F")
                p.stdin.flush()
        except BrokenPipeError:pass
        p.stdin.close()
        try:
            p.wait(timeout=82)
            while "tv" not in r:
                key,data=q.get(timeout=4)
                if key=="result":r["tv"]=data
                if key=="closed":break
            if p.returncode:
                print("C5 error",p.stderr.read().decode("ascii","replace")[-430:])
            r["exit"]=p.returncode
        finally:
            with dest.open("x") as f:json.dump(r,f,indent=2)
            if released:
                r["app"]=nhk()
                time.sleep(1.5)
                r["app"]=status()
                r["moving"]=moving("nhk")
                r["final"]=safe_input()
                r["on_return"]=sample()
                dest.write_text(json.dumps(r,indent=2))
    tv=r.get("tv",{})
    print("Errors",r["errors"],tv.get("errors"),"watchdog",tv.get("watchdog"),"TV",tv.get("after",{}).get("row"),
        "Onn",r.get("app"),r.get("moving"),r.get("final"))
if __name__=="__main__":run(*sys.argv[1:])
