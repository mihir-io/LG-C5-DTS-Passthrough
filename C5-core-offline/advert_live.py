"""Short RAM-only EIM capability trials with independent source observations."""
from advert_read import base,OUT,source,check,json,ssh,stamp,sys,re,subprocess
from advert_sim import expected,sha
from mat_activity import status
from mat_onn import moving
from core_peer import BASE
from live_core import safe_input
from advert_fedora import observe
import time,threading,collections

def program(port,mode,baseline="hdmi1",schedule=(2,2)):
    check(port in (1,3) and mode in ("same","hold","switch","movie") and (mode not in ("switch","movie") or port==1),"plan")
    check(re.fullmatch("[a-z0-9-]+",baseline),"baseline")
    ref=json.loads((OUT/(baseline+".json")).read_text())
    stock,new=expected(ref,port)
    check(ref["profile"]["config"]=="TrueHD" and ref["menu"]["soundOutput"]=="external_arc" and
          ref["menu"]["soundOutputDigital"]=="passThrough" and ref["menu"]["eArcSupport"]=="on"
          and ref["profile"]["ports"][port-1]==sha(stock),"state")
    keep={k:ref[k] for k in ("profile","services","cache","menu")}
    body=base()
    if mode in ("switch","movie"):body+=source("input_switch_tv.py").split("def menu_check(")[0]
    body+="\nREF=%r\nPORT=%d\nMODE=%r\nSWITCH=%r\nTARGET=%r\n"%(keep,port,mode,mode in ("switch","movie"),sha(new))
    body+=source("advert_window_tv.py")
    if mode=="movie":
        check(schedule in ((2,2),(3,2,3),(3,3),(2,3)),"port comparison")
        body+="\nSCHEDULE="+repr(schedule)+"\n"
        body+="\ndef compare_inputs("+source("input_switch_tv.py").split("def compare_inputs(",1)[1]+source("advert_movie_tv.py")
    check(not any(k in body for k in ("setConfigs","setSystemSettings","restart","invoke_package","insmod","cset",
                   "/dev/snd","/proc/aaudio","mixer_request")),"scope")
    compile(body,"<tv>","exec")
    return body,sha(stock),sha(new)

def source_watch(stop,measure,fedora):
    while not stop.is_set():
        try:
            if fedora:obs=observe()
            else:obs=dict(digest=safe_input(),eld=[],utc=stamp())
            measure.append(obs)
        except Exception as e:measure.append(dict(error=type(e).__name__,utc=stamp()))
        stop.wait(.85 if fedora else .48)

def summarize(r):
    print(r.get("mode"),r.get("port"),r.get("reply"),r.get("errors"),"watchdog",r.get("watchdog"))
    for name in ("onn","fedora"):
        if name in r:
            print(name,collections.Counter(x.get("digest","?")[:12] for x in r[name]))
            for v in r[name]:
                if v.get("digest")==r["target"]:
                    print([x for x in v["eld"] if "dts" in x.lower() or "coding_type" in x]);break
    for phase in dict.fromkeys(s[1] for s in r.get("samples",[])):
        rows=[s for s in r["samples"] if s[1]==phase]
        print(phase,len(rows),sorted(set((s[2] or "?")[:12] for s in rows)),rows[-1][3:])
    print(r.get("app"),r.get("frames"))

def run(pipe,pin,port,mode,name,baseline="hdmi1"):
    check(mode!="movie","use the movie controller")
    port=int(port)
    check(re.fullmatch("[a-z0-9-]+",name),"tag")
    dst=OUT/("trial-"+name+".json")
    check(not dst.exists(),"duplicate")
    body,old,new=program(port,mode,baseline)
    check(status()==BASE and safe_input()==json.loads((OUT/(baseline+".json")).read_text())["profile"]["ports"][0],"Onn")
    body+='\nprint(json.dumps(test_window()))\n'
    stop=threading.Event()
    r=dict(utc=stamp(),target=new,original=old)
    jobs=[]
    for key in (("onn","fedora") if port==3 else ("onn",)):
        r[key]=[]
        jobs.append(threading.Thread(target=source_watch,args=(stop,r[key],key=="fedora"),daemon=True))
        jobs[-1].start()
    try:
        r.update(json.loads(subprocess.check_output(ssh(pipe,pin),input=body.encode("ascii"),timeout=134)))
    finally:
        stop.set()
        for job in jobs:job.join(17)
        with dst.open("x") as f:json.dump(r,f,indent=2)
    r["app"]=status()
    r["frames"]=moving("nhk")
    r["final"]=safe_input()
    dst.write_text(json.dumps(r,indent=2))
    summarize(r)
if __name__=="__main__":run(*sys.argv[1:])
