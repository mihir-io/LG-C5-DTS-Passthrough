"""Resident session on HDMI 3 while NHK continues on HDMI 1. Use the existing package unmodified."""
from fedora_probe import *
from resident_port import build as resident,model_ref
from advert_sim import expected,sha
from advert_fedora import observe
from vlc_dts import watch,send

def once(s,b,a):
    check(s.count(b)==1,"layout "+b[:27])
    return s.replace(b,a)

def build_fed():
    program,ref=resident("fed-pre",True,True,True)
    before=program.decode()
    stock,sample=expected(ref,3)
    check((sha(stock),sha(sample))==(STOCK,TRIAL),"link")
    x=get("fed-pcm2")["tv"]
    check(x["menu"]==ref["menu"] and x["decoders"][-1][1]==[
        ["adec.p0","HDMI_PORT1","1","0","PCM","2","1"],["adec.p1","HDMI_PORT3","0","1","PCM","2","1"]]
        and x["restored"][1:12]==ref["row"][1:12],"decoder mapping")
    b=once(before,"\nPORT=1\n","\nPORT=3\nFED_ORIG=%r\nFED_TRIAL=%r\n"%(STOCK,TRIAL))
    b=once(b,"GATED="+repr(model_ref(ref)),"GATED="+repr(profile(ref)))
    owner=source("resident_port_tv.py")
    fed=owner.replace("DTS_LINK","FED_TRIAL").replace("STOCK_LINK","FED_ORIG")
    fed=fed.replace("edid_digest(1)","edid_digest(3)").replace("service_update(1,","service_update(3,")
    fed=fed.replace("PORT==1","PORT==3").replace('state["ports"][0]','state["ports"][2]')
    # HDMI 1 stays selected for setup and shutdown. Its ready video and
    # PCM are the recovery reference. Check HDMI 3 at both ends of the cable.
    fed=fed.replace("HDMI 1 bytes","HDMI 3 bytes").replace("HDMI 1 capabilities","HDMI 3 capabilities")
    b=once(b,owner,fed)
    b=once(b,"current_route(DTS_LINK)==temporary","current_route(FED_TRIAL)==temporary")
    b=once(b,"def resident_classify(",source("fedora_watch_tv.py")+"\ndef resident_classify(")
    for msg in ("encoded audio with eARC off","encoded audio before ARC return"):
        b=once(b,',"'+msg+'")',' or unclocked_core(state,row,menu,front,now),"'+msg+'")')
    b=once(b,'require(port=="HDMI_PORT3" or (inactive','require(port in ("HDMI_PORT3","HDMI_PORT1") or (inactive')
    b=once(b,'if front!="1" or port!="HDMI_PORT3":phase="away"',
           'if (front,port) not in (("1","HDMI_PORT3"),("3","HDMI_PORT1")):phase="away"')
    b=once(b,'    key=(row[1],row[3],row[4],row[8],row[9])','    row=active_row(row)\n    key=(row[1],row[3],row[4],row[8],row[9])')
    b=once(b,'    menu_sample(st,data,row,changed)\n    st["keys"]','    row=trip_route(st,data,row,changed)\n    st["keys"]')
    check(source("core_session.py") in b and source("vlc_repeat_tv.py") in b and
        before.split("vlc_trial(VideoSession(")[1]==b.split("vlc_trial(VideoSession(")[1] and
        b.count("service_update(3,")==2 and b.count("setConfigs")==1 and
        all(w not in b for w in ("service_update(1,","setSystemSettings",'"launch"','"restart"')),"session boundary")
    compile(b,"<resident HDMI 3>","exec")
    return b.encode(),ref

def owner(pipe,pin,tag,*,prepare=build_fed,handshake=None):
    check(re.fullmatch(("run" if prepare is build_fed else "auto")+"[0-9]+",tag),"session")
    dest=OUT/("fed-"+tag+".json")
    active=dest.with_suffix(".active")
    stop=dest.with_suffix(".stop")
    fault=dest.with_suffix(".fault")
    check(not any(v.exists() for v in (dest,active,stop,fault)),"unused session")
    b,ref=prepare()
    cmd=ssh(pipe,pin)
    check(status()==BASE and safe_input()==LINK and observe()["digest"]==STOCK,"source state")
    cmd[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(b))+"))'"
    tv=start(cmd)
    q=queue.Queue()
    watch(q,"tv",tv)
    r=dict(utc=stamp(),session=checked(b),errors=[],formats=[],routes=[])
    t=time.monotonic()
    try:
        tv.stdin.write(b)
        tv.stdin.flush()
        finished=False
        while time.monotonic()-t<785:
            try:key,v=q.get(timeout=.48)
            except queue.Empty:continue
            if key=="tv_done":break
            if key=="base":
                check(v["before"]==ref["profile"] and v["absent"] and v["ram_clear"],"baseline")
                r[key]=v
                send(tv,b"H")
            elif key=="profile":
                r[key]=v
                check(v["temporary"]==profile(ref),"trial profile")
                print("LG profile confirmed",stamp(),flush=True)
                send(tv,b"P")
            elif key=="active":
                r[key]=stamp()
                active.write_text(r["session"])
                print("Driver ready",r[key],flush=True)
            elif key=="tick":
                if not finished:
                    if stop.exists() or time.monotonic()-t>660:
                        send(tv,b"F")
                        finished=True
                    else:send(tv,b"K" if handshake is None else handshake.tick())
            elif key=="stop":
                if not finished:
                    print("Guard requested return",stamp(),flush=True)
                    fault.touch(exist_ok=False)
                    # Allow the finite switch test to restore the menu and
                    # return to NHK. Never renew a rejected lease.
                    until=time.monotonic()+14
                    while time.monotonic()<until and not stop.exists():time.sleep(.3)
                    send(tv,b"F")
                    finished=True
            elif key in ("route","format"):
                r["routes" if key=="route" else "formats"].append(v)
                if key=="route":print(v[:10],flush=True)
            elif key=="audio_event":
                if "accepted" in v or "Output Format" in v:print(v[-128:],flush=True)
            elif key=="edid_event":
                r.setdefault("edid_events",[]).append(v)
                if handshake is not None:handshake.event(v)
                print("HDMI 3",v[0],v[1],flush=True)
            elif key=="renewed":r["renewals"]=v
            else:
                r[key]=v
                if key in ("core","end","reason"):
                    if active.exists():active.unlink()
                    print(key, v if isinstance(v,str) else (v.get("errors"),v.get("restored"),v.get("model_restored")),flush=True)
                if key=="end":break
    except Exception as e:r["errors"].append(str(e)[:147])
    finally:
        if active.exists():active.unlink()
        try:
            tv.stdin.close()
            r["exit"]=tv.wait(timeout=175)
            if tv.returncode:r["errors"].append(tv.stderr.read().decode("ascii","replace")[-256:])
        except Exception as e:r["errors"].append(str(e)[:85])
        try:
            r["nhk"]=[status(),moving("nhk"),safe_input()]
            r["fed"]=observe()["digest"]
        except Exception as e:r["errors"].append(str(e)[:88])
        r["finished"]=stamp()
        with dest.open("x") as f:json.dump(r,f,indent=2)
        print("Cleanup",r["errors"],r.get("fed"),r.get("nhk"))
if __name__=="__main__":owner(*sys.argv[1:])
