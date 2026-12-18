"""Independent read-only checks with the same passive fields as the VLC trial."""
import sys,json,subprocess
from core_peer import status,BASE,IDLE,LINK,stamp,ssh,checked,check
from live_core import safe_input
from vlc_package import bundle,assets,inspect,OUT
from onn_ma import plex_idle

def check_devices(pipe,pin,mode):
    isolation=mode in ("isolate-pre","isolate-post")
    if isolation:mode="mat-"+mode.split("-")[1]
    check(mode in ("pre","post","sync-pre","sync-post","loop-pre","loop-post","manual-pre","manual-post","ma-pre","ma-post","resident-pre","resident-post","mat-pre","mat-post"),"mode")
    mat=mode.startswith("mat-")
    resident=mat or mode.startswith("resident-")
    ma=resident or mode.startswith("ma-")
    manual=ma or mode.startswith("manual-")
    repeat=manual or mode.startswith("loop-")
    sync=mode.startswith("sync-")
    prefix="resident-" if resident else "ma-" if ma else "manual-" if manual else "loop-" if repeat else ("sync-" if sync else "dts-")
    mode=mode.split("-")[-1]
    if mat:prefix="isolate-" if isolation else "mat-"
    probe=bundle(False)
    res=subprocess.run(ssh(pipe,pin),input=probe,stdout=subprocess.PIPE,timeout=15)
    res.check_returncode()
    k,r=json.loads(res.stdout)
    check(k=="base" and r["ram_clear"] and r["absent"],"state")
    if mat:
        from mat_activity import status as current_status
    else:current_status=status
    r.update(utc=stamp(),input=safe_input(),onn=current_status(),probe=checked(probe))
    print("stock",r["before"]["config"],r["pcm"][-1],r["flags"],r["onn"],r["input"]==LINK,flush=True)
    if mode=="pre":
        assets()
        if sync:
            from vlc_package import sync_assets
            r["video"]=checked(sync_assets())
        if mat:
            from vlc_package import profile_control
            r["profile_session"]=checked(profile_control())
        elif manual:
            if ma:
                from onn_ma import verify_files,MEDIA
            else:
                from onn_clips import verify_files,MEDIA
            verify_files()
            r["files"]=MEDIA
        elif repeat:
            from vlc_package import loop_assets
            r["video"]=checked(loop_assets())
        inspect()
        r["session"]=checked(bundle(True,repeat,manual,ma,resident))
        print("verified",r["session"],flush=True)
    else:
        before=json.loads((OUT/(prefix+"pre.json")).read_text())
        r["identical"]=before["before"]==r["before"]
        print("HDMI profile, receiver and database comparison",r["identical"])
    (OUT/(prefix+mode+".json")).write_text(json.dumps(r,indent=2)+"\n")
    check(r["input"]==LINK and (r["onn"]==BASE or (manual and mode=="pre" and r["onn"]==IDLE)
          or (ma and mode=="pre" and plex_idle(r["onn"])))
          and r.get("identical",True),"before/after mismatch")
if __name__=="__main__":check_devices(*sys.argv[1:])
