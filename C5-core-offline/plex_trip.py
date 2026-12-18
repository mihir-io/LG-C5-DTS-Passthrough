"""Observe Plex first. Only send explicit Play after a verified return and pause."""
from plex_resident import session,SNAP,TRIAL_LINK,source,check
from resident_port import LOG,model_ref,load_reference
from resident_pair import return_nhk,check_live,playing,home,shell,moving,watch,safe_input
from mat_activity import sample,status
from switch_onn import short
from advert_read import base
from core_peer import start,stamp,ssh
import queue,time,json,sys,re

def title_pixels():
    # Compare the already visually verified heading, audio badge and focus
    # against the details page reached by Back. Do not retain screenshots.
    import struct,subprocess
    from core_peer import ADB
    raw=subprocess.check_output(ADB+["exec-out","screencap"],timeout=11)
    w,h,f=struct.unpack("<III",raw[:12])
    head=len(raw)-w*h*4
    check((w,h)==(1920,1080) and head in (12,16) and f in (1,2),"Onn display changed")
    def light(x,y):
        n=head+4*(y*w+x)
        return min(raw[n:n+3])>190
    return [[light(x,y) for x in range(left,right,2) for y in range(top,bottom,2)]
             for left,top,right,bottom in [(134,233,855,291),(1485,588,1735,616),(163,575,343,618)]]

def body(mode,reopen=False):
    check(mode in ("auto","optical","listen"),"path")
    ref=load_reference(SNAP)
    keep={k:ref[k] for k in ("cache","menu","services")}
    keep["profile"]=model_ref(ref)
    code=base()+source("advert_window_tv.py").split("def observe_for(")[0]
    code=code[:code.index("def service_update(")]+code[code.index("def dynamic_target("):]
    code+='\nMODULE="/sys/module/earc_route"\n'+"def statnum("+source("core_session.py").split("def statnum(")[1].split("def check_active(")[0]
    code+="\nPORT=1\nREF=%r\nPATH=%r\n"%(keep,mode)+source("resident_pair_tv.py").split("def monitor_link(")[0]
    if mode!="listen":
        code+="\ndef choices("+source("setting_read.py").split("def choices(")[1].split("def sound_snapshot(")[0]
        code+=source("setting_trip_tv.py").split("def sound_trip(")[0]
    monitor=source("fedora_probe_tv.py")
    monitor=monitor[:monitor.index("def selected_audio(")]+monitor[monitor.index("def signal_sample("):monitor.index("def test_input(")]
    monitor=monitor.replace("edid_digest(3)","edid_digest(1)").replace("row=selected_audio()", 'r["ports_seen"].append(output_ports())\n        row=read_state()')
    code+=source("renew_outputs_tv.py")+"\n"+monitor+"\nTRY_BACK=%r\n"%reopen+source("plex_trip_tv.py")
    check(code.count("setSystemSettings")==int(mode!="listen") and
        all(x not in code for x in ("service_update(","updateEdid","setConfigs","invoke_package",'"restart"','"launch"',"insmod")),"observer scope")
    compile(code,"<HDMI1 menu comparison>","exec")
    return code.encode("ascii")

def brief(data):
    print("TV",data["errors"],data["rows"][-1:],data["signal"][-1][1:3],
          "EDID",data["signal"][-1][3][:10],"events", [s.split("Format : ")[-1] for s in data["out"] if "eARC Output Format" in s],
          "verified",bool(data.get("verified")),flush=True)

def run(pipe,pin,tag,mode,index,extra=None):
    owner=session(tag)
    check(re.fullmatch(r"[0-9]{2}",index),"index")
    dest=LOG/(tag+"-plex-"+mode+"-"+index+".json")
    check(not dest.exists(),"existing trial")
    check(extra in (None,"back"),"follow-up")
    data=body(mode,extra=="back")
    r=dict(session=owner,mode=mode,start=stamp(),errors=[])
    cmd=ssh(pipe,pin)
    cmd[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(data))+"))'"
    tv=start(cmd)
    q=queue.Queue()
    watch(q,"tv",tv)
    def receive(kind,seconds):
        k,v=q.get(timeout=seconds)
        check(k==kind,"missing "+kind+" got "+k)
        r[k]=v
        return v
    def command(c):
        tv.stdin.write(c)
        tv.stdin.flush()
    def collect(phase,limit):
        end=time.monotonic()+limit
        src=r[phase+"_onn"]=[]
        prev=None
        while time.monotonic()<end and q.empty():
            try:
                v=sample()
                src.append(v)
                if short(v)!=prev:
                    print(v["utc"][11:19],short(v),flush=True)
                    prev=short(v)
            except Exception as ex:r["errors"].append("sample "+type(ex).__name__)
            time.sleep(.23)
        a=receive(phase,5)
        brief(a)
        v=sample()
        f=moving("plex")
        v2=sample()
        src.extend((v,v2))
        r[phase+"_frames"]=f
        print("Onn",short(v2),"frames",f,flush=True)
        return a,v,v2
    try:
        command(data)
        receive("start",13)
        v=r["before"]=sample()
        check(v["plex"] and v["hdmi"]=="trial" and not v["outputs"] and v["state"]!="PLAYING"
              and status()["formats"]=="5,6,7,8,14","need verified title page")
        if extra:
            pixels=title_pixels()
            check(all(sum(v)>100 for v in pixels) and sum(pixels[2])>.65*len(pixels[2]),"initial details image")
        r["resume"]=stamp()
        shell("input keyevent KEYCODE_DPAD_CENTER")
        time.sleep(2.5)
        r["playing"]=check_live("DTS_HD",16)
        f=r["frames"]=moving("plex")
        print("Initial DTS-HD",short(r["playing"]),f,flush=True)
        check(0<f[0]<f[1] and session(tag)==owner,"no video or owner")
        command(b"P")
        a,v,w=collect("natural",54)
        check(not a["errors"] and a["verified"]["inode"]==r["start"]["inode"],"TV observation")
        if mode!="listen" and all(x["state"]=="PAUSED" and x["hdmi"]=="trial" and x["plex"]
            and not x["outputs"] for x in (v,w)):
            check(session(tag)==owner and safe_input()==TRIAL_LINK,"owner or EDID changed")
            command(b"A")
            receive("ready",6)
            again=r["pre_play"]=sample()
            check(again["plex"] and again["hdmi"]=="trial" and again["state"]=="PAUSED","no longer paused")
            r["play"]=stamp()
            print("Single Play after natural observation",r["play"],flush=True)
            shell("input keyevent KEYCODE_MEDIA_PLAY")
            obs,aa,bb=collect("assisted",26)
            if (extra and not obs["errors"] and all(c["plex"] and c["state"]=="PLAYING" and
                  c["hdmi"]=="trial" and not c["outputs"] for c in (aa,bb))):
                r["back"]=stamp()
                shell("input keyevent KEYCODE_BACK")
                time.sleep(3)
                page=sample()
                check(page["plex"] and page["state"]!="PLAYING" and not page["outputs"],"details not ready")
                new=title_pixels()
                diff=r["screen_differences"]=[sum(a!=b for a,b in zip(x,y))/len(x) for x,y in zip(pixels,new)]
                check(diff[0]<.03 and diff[1]<.05 and diff[2]<.16 and sum(new[2])>.65*len(new[2]),"different title or focus")
                check(session(tag)==owner and safe_input()==TRIAL_LINK,"changed owner")
                command(b"R")
                receive("title",6)
                r["fresh_resume"]=stamp()
                print("Resume on matching details page",diff,flush=True)
                shell("input keyevent KEYCODE_DPAD_CENTER")
                time.sleep(2.5)
                r["fresh"]=check_live("DTS_HD",18)
                command(b"P")
                collect("reopened",20)
    except Exception as e:r["errors"].append(type(e).__name__+" "+str(e)[:174])
    finally:
        try:tv.stdin.close()
        except Exception:pass
        try:
            r["exit"]=tv.wait(timeout=30)
            err=tv.stderr.read().decode("ascii","replace")
            if err:r["errors"].append(err[-235:])
        except Exception as ex:r["errors"].append(str(ex)[:118])
        try:
            home()
            r["nhk"]=return_nhk()
        except Exception as ex:r["errors"].append(str(ex)[:118])
        r["finished"]=stamp()
        with dest.open("x") as f:json.dump(r,f,indent=2)
        print("End",r["errors"],r.get("nhk",{}).get("state"),r.get("nhk",{}).get("frames"),flush=True)

if __name__=="__main__":run(*sys.argv[1:])
