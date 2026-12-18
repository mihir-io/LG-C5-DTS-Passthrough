"""Human-paced physical cable tests. Wait for the operator at each cable change.
In autonomous mode one Fedora process chooses when to reopen and change format.
Only the C5 supervisor can choose an input or output during recovery.
"""
from fedora_probe import *
from vlc_dts import watch
from fedora_resident import once
from renew_resident import prepare

def monitor():
    b=build("DTS_HD").decode().split("def lease():")[0]
    b+=source("renew_outputs_tv.py")+"\n"+source("cable_probe_tv.py")
    check(all(x not in b for x in ("updateEdid","setConfigs","setSystemSettings","invoke_package","insmod",'"restart"')),"passive scope")
    compile(b,"<cable monitor>","exec")
    return b.encode("ascii")

def player(k):
    b=program(k)
    b=once(b.decode("ascii"),"start+90","start+490").encode("ascii")
    compile(b,"<source>","exec")
    return b

def run(pipe,pin,tag,kind,session,*,join=False,autonomous=False):
    check(kind in ("inactive","active","orei") and re.fullmatch("auto[0-9]+",session) and re.fullmatch("[a-z0-9-]+",tag),"run")
    dst=OUT/("cable-"+tag+".json")
    flags=dst.with_suffix(".cmd")
    state=dst.with_suffix(".state")
    root=OUT/("fed-"+session+".active")
    check(not any(f.exists() for f in (dst,flags,state)),"reuse")
    cmd=ssh(pipe,pin)
    if join:
        if autonomous:
            from autonomous_resident import test_recipe as recipe
            from autonomous_source import source_program
            body=monitor()
        else:
            from join_resident import build_join as recipe
            from join_probe import join_monitor
            body=join_monitor(kind)
        grant=root.with_suffix("."+kind+"-on")
        restored=root.with_suffix("."+kind+"-ready")
        check(not grant.exists() and not restored.exists(),"fresh physical test")
    else:body=monitor()
    if not join and kind=="orei":
        from cable_resident import sink_prepare as recipe
    elif not join:recipe=prepare
    check(root.read_text()==checked(recipe()[0]) and not root.with_suffix(".stop").exists(),"active owner")
    players={"DTS_HD":source_program()} if autonomous else {k:player(k) for k in ("DTS_HD","DTS")}
    cmd[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(body))+"))'"
    r=dict(utc=stamp(),test=kind,owner=session,observer=checked(body),sources={k:checked(v) for k,v in players.items()},
        operations=[],fed=[],rows=[],signal=[],out=[],errors=[])
    q=queue.Queue()
    p=None
    tv=None
    seen=0
    start_t=time.monotonic()
    last_k=last_s=0
    current="-"
    phase="before"
    ready=False
    def note(action):
        r["operations"].append([stamp(),r["rows"][-1][0][0] if r["rows"] else None,action])
        print(*r["operations"][-1],flush=True)
    def write(ch):
        if autonomous:check(ch in (b"K",b"F",b"S"),"passive monitor only")
        tv.stdin.write(ch)
        tv.stdin.flush()
    def close():
        nonlocal p,current
        if not p:return
        old,p=p,None
        current="-"
        trace=old.close()
        r["fed"].append(trace)
        end=trace["events"][-1] if trace["events"] else []
        note(["released",trace["exit"],end[:2],trace["stderr"][-130:]])
    def launch(k):
        nonlocal p,current
        if autonomous:check(not initial and not r["fed"],"single Fedora process")
        check(p is None and ready and k in players,"source command")
        if join and "switch" in r:check(phase=="verified","awaiting verified recovery")
        row=r["rows"][-1]
        s=r["signal"][-1]
        check(row[0][8:10]==["On","0"] and all(row[1][i][0]=="1" for i in (1,2))
            and s[2]=="eARC" and s[3]==get("fed-pre")["profile"]["connected"] and
            s[4]==get("fed-pre")["menu"] and s[5][2]==TRIAL and
            row[0][0]-s[0]<3700000 and (phase!="disconnected" or kind=="inactive"),"no confirmed output")
        check(s[1]==("com.webos.app.hdmi3" if "switch" in r else "com.webos.app.hdmi1"),"foreground")
        p=Peer(k,players[k])
        current=k
        note(["start",k])
    def process(key,v):
        nonlocal ready
        if key=="lab":
            r.setdefault("lab",[]).append(v)
            print("Test",v,flush=True)
        elif key in ("rows","signal","out","errors"):
            r[key].append(v)
        elif key!="tv_done":r[key]=v
        if key=="ready":ready=True
    def info():
        if not r["rows"] or not r["signal"]:return {}
        row,ports,h,out,i,c=r["rows"][-1]
        sig=r["signal"][-1]
        f=p.records[-1] if p and p.records else None
        s=dict(elapsed=round(time.monotonic()-start_t,1),utc=stamp(),phase=phase,player=current,
            fed=(f[1][:2] if isinstance(f[1],list) else f[1]) if f else None,link=ports,row=row,hdmi=h,output=out[2:],id=i,accepted=c,
            menu=[sig[1],sig[2],sig[4].get("soundOutput"),sig[4].get("soundOutputDigital")],
            edid=[(x or "")[:8] for x in sig[5]],events=[x[-91:] for x in r["out"]
                 if "accepted" in x or "Output Format" in x or "_cb_output_status" in x][-4:],
            last=r["operations"][-1:] or None,errors=r["errors"][-2:])
        return s
    try:
        flags.touch(exist_ok=False)
        check(status()==BASE and safe_input()==LINK,"Onn NHK")
        tv=start(cmd)
        watch(q,"tv",tv)
        tv.stdin.write(body)
        tv.stdin.flush()
        initial=False
        fed_seen=starts=0
        unsafe_since=None
        while time.monotonic()-start_t<525:
            try:
                key,v=q.get(timeout=.09)
                process(key,v)
                if key=="tv_done":break
            except queue.Empty:pass
            now=time.monotonic()
            if not root.exists() or any(root.with_suffix(x).exists() for x in (".stop",".fault")):
                note("owner stopped")
                break
            if not ready:
                check(now-start_t<20 and not r["errors"],"observer startup")
                continue
            if now-last_k>=.39:
                write(b"K")
                if p and p.proc.poll() is None:
                    try:p.send(b"K")
                    except OSError:pass
                last_k=now
            if not r["signal"] or not r["rows"]:continue
            if join and not autonomous and phase=="returned" and r.get("lab") and r["lab"][-1][1] in ("HDMI 3 active","original eARC route"):
                with grant.open("x") as g:g.write(root.read_text())
                note("route restored and cable confirmed")
                phase="verifying"
            if join and phase=="verifying" and restored.exists() and restored.stat().st_size>0:
                detail=json.loads(restored.read_text())
                check(detail[:2]==[kind,r["ready"][1]],"wrong test or driver")
                r["verified"]=detail
                note("advertisement verified")
                phase="verified"
            if not initial:
                launch("DTS_HD")
                initial=True
            if p:
                x=r["rows"][-1]
                if autonomous:
                    for event,v in p.records[fed_seen:]:
                        fed_seen+=1
                        if event=="sample":continue
                        if event=="ready":
                            starts+=1
                            check(starts==1 or phase in ("verifying","verified"),"unconfirmed reopen")
                            current=v[0]
                        if event=="done":current="waiting"
                        if event=="complete":current="complete"
                        note(["Fedora",event,v[:2] if isinstance(v,list) else v])
                    unsafe=x[0][8:10]!=["On","0"] or x[1][1][0]!="1" or x[1][2][0]!="1"
                    if current in ("DTS","DTS_HD") and unsafe:
                        if unsafe_since is None:unsafe_since=now
                        check(starts==1 and now-unsafe_since<2,"physical path unavailable")
                    else:unsafe_since=None
                    if p.proc.poll() is not None:
                        check(current=="complete" and starts==3 and phase=="verified","Fedora did not finish")
                        note("automatic playback complete")
                        break
                    if "switch" not in r and "requested" not in r and p.records and p.records[-1][0]=="sample" and p.records[-1][1][1]:
                        write(b"S")
                        r["requested"]=stamp()
                        note("switch")
                elif (x[0][8:10]!=["On","0"] or x[1][1][0]!="1" or x[1][2][0]!="1" or
                        r["signal"][-1][2]!="eARC" or p.proc.poll() is not None):
                    note("source cutoff")
                    close()
                elif "switch" not in r and "requested" not in r and p.records and p.records[-1][0]=="sample" and p.records[-1][1][1]:
                    write(b"S")
                    r["requested"]=stamp()
                    note("switch")
            lines=flags.read_text(encoding="ascii").splitlines()
            if seen<len(lines):
                action=lines[seen].strip()
                seen+=1
                note(action)
                if action=="end":break
                elif action in ("off","on"):
                    ix={"inactive":0,"active":2,"orei":1}[kind]
                    target="1" if action=="on" else "0"
                    if r["rows"][-1][1][ix][0]!=target:
                        note("awaiting matching physical 5V indication")
                    elif action=="on" and phase=="disconnected":
                        phase="returned"
                        if autonomous:
                            check(p and current=="waiting" and any(e=="edid" for e,v in p.records),"source never lost display")
                            with grant.open("x") as g:g.write(root.read_text())
                            p.send(b"C")
                            note("operator hold released")
                            phase="verifying"
                        elif join:
                            check(not p and r.get("lab") and r["lab"][0][1]=="physical loss","unobserved cable loss")
                            write(b"J")
                    elif action=="off" and phase=="before":phase="disconnected"
                elif action=="stop":close()
                elif not autonomous and action in ("ma","core"):
                    if (join and phase!="verified") or (phase=="disconnected" and kind!="inactive"):note("physical return pending")
                    else:
                        close()
                        k="DTS_HD" if action=="ma" else "DTS"
                        try:launch(k)
                        except ValueError as e:note(str(e))
                else:raise ValueError("unknown command")
            if now-last_s>.45:
                state.write_text(json.dumps(info(),separators=(",",":")))
                last_s=now
    except Exception as ex:r["errors"].append(str(ex)[:126])
    finally:
        try:close()
        except Exception as ex:r["errors"].append("Fedora "+str(ex)[:110])
        if tv:
            try:
                if tv.poll() is None:write(b"F")
                tv.stdin.close()
                r["exit"]=tv.wait(timeout=32)
                err=tv.stderr.read().decode("ascii","replace")
                if err:r["errors"].append(err[-300:])
            except Exception as ex:r["errors"].append(str(ex)[:100])
            while not q.empty():process(*q.get())
        try:r["nhk"]=[status(),moving("nhk"),safe_input()]
        except Exception as ex:r["errors"].append(str(ex)[:100])
        r["finished"]=stamp()
        with dst.open("x") as f:json.dump(r,f,separators=(",",":"))
        print("Finish",r.get("home"),r["errors"],r.get("nhk"),flush=True)
if __name__=="__main__":run(*sys.argv[1:])
