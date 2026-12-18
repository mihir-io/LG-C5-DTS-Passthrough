"""One bounded HDMI 3 comparison. NHK remains on HDMI 1 throughout."""
from fedora_source import Peer,program,stamp,source,check,checked,STOCK,TRIAL,subprocess,json,time,queue,threading
from advert_read import base,OUT,ssh,sys,re
from core_peer import BASE,start,LINK
from mat_activity import status
from mat_onn import moving
from live_core import safe_input
def get(n):return json.loads((OUT/(n+".json")).read_text())
def pcm_gap():
    data=program("PCM")
    check(data.count(STOCK.encode())==1,"unexpected PCM link")
    return data.replace(STOCK.encode(),TRIAL.encode())
def profile(ref):
    from resident_port import model_ref
    p=model_ref(ref)
    p["ports"][0]=LINK
    p["ports"][2]=TRIAL
    return p
def build(codec,path="listen",recover=False,quiet=False):
    check(codec in ("PCM","DTS","DTS_HD") and path in ("listen","auto","optical"),"codec or path")
    ref=get("fed-pre")
    p=ref["profile"] if codec=="PCM" else profile(ref)
    b=base()+source("input_switch_tv.py").split("def menu_check()")[0]
    b+=source("advert_window_tv.py").split("def observe_for(")[0]
    b+='\nREF=%r\nPROFILE=%r\nCODEC=%r\nPATH=%r\nLG1="com.webos.app.hdmi1"\nLG3="com.webos.app.hdmi3"\n'%(
        {k:ref[k] for k in ("services","menu","cache")},p,codec,path)
    if not recover:b=b[:b.index("def service_update(")]+b[b.index("def dynamic_target("):]
    else:
        check(path!="listen" and codec!="PCM","recovery scope")
        b+="\nPORT=3\nSTOCK3=%r\n"%STOCK+source("fedora_recover_tv.py")
    if path!="listen":
        check(codec!="PCM","stream")
        b+="\ndef choices("+source("setting_read.py").split("def choices(")[1].split("def sound_snapshot(")[0]
        b+=source("setting_trip_tv.py").split("def sound_trip(")[0]+source("fedora_change_tv.py")
    if quiet:
        check(recover and path=="optical" and codec=="DTS","pause control scope")
        anchor="    rd,wr=os.pipe()\n    pid=os.fork()\n    if not pid:\n        os.close(rd)\n        try:trip_owner"
        check(b.count(anchor)==1,"pause before menu")
        b="PCM_GAP="+repr(quiet=="pcm")+"\n"+source("fedora_pause_tv.py")+"\n"+b.replace(anchor,"    close_before_change(r)\n"+anchor)
    b+=source("fedora_probe_tv.py")
    if recover:b=b.replace("else:change_and_return(r)","else:\n            change_and_return(r)\n            reconnect_source(r)")
    check(all(s not in b for s in ("invoke_package","setConfigs",'"restart"',"insmod","service_update(1,"))
        and b.count("updateEdid")==b.count("service_update(3,")==int(recover)
        and b.count("setSystemSettings")==int(path!="listen"),"observer")
    compile(b,"<switch>","exec")
    return b.encode()
def summary(r):
    t=r.get("tv",{})
    print("Errors",r["errors"],t.get("errors"),"front",t.get("front"),"id",t.get("instance"),"guard",t.get("guard"))
    print("Audio changes",[(round((x[0]-t["start"])/1e6,2),x[1:6],x[7:10]) for i,x in enumerate(t.get("rows",[]))
        if i==0 or x[1:10]!=t["rows"][i-1][1:10]][:20])
    print("Menu",t.get("menu"),"events",t.get("events"))
    print("Output",*[x.split("earc_route: ")[-1][-99:] for x in t.get("out",[]) if "accepted" in x or "ARC Output Format" in x][-12:])
    print("Final",t.get("final"),t.get("restored"),"NHK",r.get("nhk"),"Fedora",r.get("fed",{}).get("events",[None])[-1:])
def probe(pipe,pin,tag,codec,path="listen",session=None,control=None,*,observer=None,player_factory=program):
    dst=OUT/("fed-"+tag+".json")
    check(re.fullmatch("[a-z0-9-]+",tag) and not dst.exists(),"label")
    if session and observer is None:
        from fedora_resident import build_fed
        check(re.fullmatch("run[0-9]+",session) and (OUT/("fed-"+session+".active")).read_text()==checked(build_fed()[0])
              and not (OUT/("fed-"+session+".stop")).exists(),"active supervisor")
    check(control in (None,"quiet","pcm"),"control")
    if observer is not None:
        check(control is None and (not session or re.fullmatch("auto[0-9]+",session)) and
              b"updateEdid" not in observer and b"setConfigs" not in observer,"passive observer")
    body=observer if observer is not None else build(codec,path,session is not None,control)
    player=player_factory(codec)
    check(safe_input()==LINK and status()==BASE,"Onn and NHK")
    cmd=ssh(pipe,pin)
    cmd[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(body))+"))'"
    r=dict(utc=stamp(),code=checked(body),source=checked(player),errors=[])
    p=Peer(codec,player)
    tv=None
    try:
        kind,data=p.q.get(timeout=9)
        check(kind=="ready","Fedora playback declined")
        print("Source ready",data[:2],data[3],flush=True)
        p.send(b"K")
        time.sleep(.46)
        tv=start(cmd)
        tv.stdin.write(body)
        tv.stdin.flush()
        q=queue.Queue()
        threading.Thread(target=lambda:q.put(tv.stdout.readline()),daemon=True).start()
        extended=path=="extended" and observer and b"DWELL_SECONDS=180\n" in observer
        mixed=path=="mixed" and observer and b"watch_route(r,94)" in observer
        end=time.monotonic()+(250 if extended else 138 if mixed else 60)
        while True:
            try:
                result=q.get(timeout=.38)
                if result.strip()==b'"buds_active"' and path=="bt_audio":
                    check(observer and b'print(\'"buds_active"\'' in observer and not r.get("stop")
                          and not r.get("allow_buds") and p.proc.poll() is None,"unexpected Bluetooth cue")
                    p.send(b"B")
                    r["allow_buds"]=stamp()
                    threading.Thread(target=lambda:q.put(tv.stdout.readline()),daemon=True).start()
                    continue
                if result.strip()==b'"close"' and control:
                    check(session and "paused" not in r and "before_reset" not in r,"unexpected pause")
                    r["paused"]=p.close()
                    a=r["paused"]
                    check(a["exit"]==0 and a["events"][-1][0]=="done" and a["events"][-1][1][0]==0
                        and a["events"][-1][1][2:4]==[[4,130,0,2],"closed"],"source close")
                    print("Confirmed Fedora released HDMI",flush=True)
                    if control=="pcm":
                        r["pre_pcm"]=r.pop("paused")
                        p=Peer("PCM",pcm_gap())
                        kind,data=p.q.get(timeout=4)
                        check(kind=="ready" and data[0]=="PCM","silent gap failed")
                        p.send(b"K")
                        print("Silent PCM started",flush=True)
                    tv.stdin.write(b"P")
                    tv.stdin.flush()
                    threading.Thread(target=lambda:q.put(tv.stdout.readline()),daemon=True).start()
                    continue
                if result.strip()==b'"reopen"':
                    check(observer is None and session and "before_reset" not in r,"unexpected request")
                    r["before_reset"]=r.pop("paused") if control=="quiet" else p.close()
                    check(r["before_reset"]["exit"]==0 and r["before_reset"]["events"][-1][0]=="done"
                        and r["before_reset"]["events"][-1][1][2:4]==[[4,130,0,2],"closed"],"source busy")
                    p=Peer(codec,player)
                    kind,data=p.q.get(timeout=6)
                    check(kind=="ready","Fedora did not accept the renewed block")
                    print("Reopened",data[:2],flush=True)
                    p.send(b"K")
                    threading.Thread(target=lambda:q.put(tv.stdout.readline()),daemon=True).start()
                    continue
                if result:r["tv"]=json.loads(result)
                break
            except queue.Empty:pass
            check(time.monotonic()<end,"TV deadline")
            if session and (OUT/("fed-"+session+".fault")).exists() and not r.get("stop"):
                tv.stdin.write(b"F")
                tv.stdin.flush()
                r["stop"]=True
                if p.proc.poll() is None:p.send(b"F")
            if r.get("stop"):continue
            if p.proc.poll() is None:
                try:p.send(b"K")
                except OSError:pass
            elif path=="listen" and not r.get("stop") and tv.poll() is None:
                tv.stdin.write(b"F")
                tv.stdin.flush()
                r["stop"]=True
    except Exception as e:r["errors"].append(str(e)[:150])
    finally:
        try:r["fed"]=r.pop("paused") if "paused" in r else p.close()
        except Exception as e:r["errors"].append("Fedora "+str(e)[:95])
        if tv:
            try:
                tv.stdin.close()
                r["exit"]=tv.wait(timeout=55)
                err=tv.stderr.read().decode("ascii","replace")
                if err:r["errors"].append(err[-310:])
            except Exception as e:r["errors"].append(str(e)[:86])
        try:r["nhk"]=[status(),moving("nhk"),safe_input()]
        except Exception as e:r["errors"].append(str(e)[:88])
        with dst.open("x") as f:json.dump(r,f,indent=2)
        summary(r)
if __name__=="__main__":probe(*sys.argv[1:])
