"""Offline checks of the silent HDMI 3 sequence and player navigation."""
from verify_reopen import *
from verify_fedora import SINK
from mixed_probe import PLAN,mixed_observer,mixed_program,pack,truehd
from functools import lru_cache

@lru_cache(maxsize=4)
def media(codec):
    return checked(truehd() if codec=="MAT" else pack(codec))

def source_trace(tag,*,lab_ref=None):
    r=get("fed-"+tag)
    t=r["tv"]
    f=r["fed"]
    observer=mixed_observer()
    player=mixed_program(PLAN[0][0])
    if lab_ref is not None:
        from rust_lab import boot,reference,fedora_endpoint
        observer=boot(observer,reference(lab_ref))
        player=fedora_endpoint(player.decode("ascii")).encode("ascii")
    check(not any((r["exit"],r["errors"],t["errors"],f["exit"],f["stderr"],t["guard"]))
          and t["instance"] and t["front"]=="com.webos.app.hdmi3" and
          t["restored"][1:12]==get("fast-pre")["row"][1:12] and
          r["code"]==checked(observer) and r["source"]==checked(player),
          "sequence or rollback")
    if lab_ref is None:nhk(r["nhk"])
    else:
        from check_rust_earc import moving
        moving(r["nhk"])
        moving(get("rust-nhk-"+tag))
    events=iter(f["events"])
    def event(k):
        name,v=next(events)
        check(name==k,"expected "+k)
        return v
    starts=[]
    cursor=0
    for i,(codec,action,span) in enumerate(PLAN):
        ready=event("ready")
        fmt,pid,spec,aes,edid,digest=ready
        high=codec in ("DTS_HD","MAT")
        check(fmt==codec and pid>0 and edid==TRIAL and digest==media(codec)
              and aes==[4 if codec=="PCM" else 6,130,0,14 if high else 2]
              and "format: S16_LE" in spec and "channels: "+("8" if high else "2") in spec
              and any(s.startswith("rate: "+("192000" if high else "48000")+" ") for s in spec),"ALSA format")
        a,frame,sec=event("position")
        if action=="start":cursor=0
        if action=="seek":cursor=(cursor+48)%96
        check(a==action and frame==cursor,"navigation")
        if starts:
            gap=sec-starts[-1]-PLAN[i-1][2]
            check(2.3<=gap<5 if action=="resume" else 0<=gap<3,"source interval")
        starts.append(sec)
        samples=[]
        for key,z in events:
            if key=="done":break
            # Completed writes arrive in groups of 21 on the 48 kHz path.
            # Allow only a single identical reading, with live ALSA throughout.
            check(key=="sample" and z[1] and z[2]==TRIAL and
                  (not samples or (z[3]>=samples[-1][3] and 0<z[0]-samples[-1][0]<.85)) and
                  (len(samples)<2 or z[3]>samples[-2][3]),"stalled source")
            samples.append(z)
        check(len(samples)>=6 and samples[-1][0]>span-.85 and key=="done" and not z[0] and
              z[1]>=samples[-1][3] and z[2:]==[[4,130,0,2],"closed",SINK,""],"source exit")
        audio_seconds=z[1]*3*(.020 if codec=="MAT" else 512/48000)
        check(span-.24<=audio_seconds<=span+.85,"submitted frame duration")
        cursor=(cursor+3*z[1])%96
    end=event("finished")
    check(end-starts[-1]>=PLAN[-1][2] and not list(events),"truncated playback")
    return starts,end

def mixed(tag,owner,*,prior=0,lab_ref=None):
    starts,end=source_trace(tag,lab_ref=lab_ref)
    t=get("fed-"+tag)["tv"]
    sig=t["signal"]
    start=t["start"]
    ident=t["instance"]
    check(all(x[1]==ident and x[3:5]==[TRIAL,"eARC"] for x in sig) and
          t["profile3"]==[TRIAL,ident,prior+7] and sig[0][2]==prior and
          owner["core"]["driver"]["counters"]["hd_status_accepts"]==prior+7,"residency")
    callbacks=[(time_of(l),l.split("Output Format : ")[-1]) for l in t["out"] if "eARC Output Format :" in l]
    # The seek in core retained the route. Count the original open only.
    streams=["DTS_HD","DTS_HD","DTS_HD","MAT","DTS","DTS","DTS_HD","MAT","DTS"]
    check(len(callbacks)==2*len(streams),"missing output events")
    for codec,(a,mode),(b,off) in zip(streams,callbacks[::2],callbacks[1::2]):
        hz="48000" if codec=="DTS" else "192000"
        token="mat 8" if codec=="MAT" else "??? 2" if codec=="DTS" else "??? 8"
        check(mode=="1, "+hz and off=="0, 48000" and b-a>2500000 and
              any(0<=time_of(l)-a<12000 and ("ARC "+token+" ch") in l and hz+" Hz" in l
                  for l in t["out"]),"wrong route")
    windows=[]
    # The two clocks are local. Use the interior of each playback interval,
    # then independently require C5-side clock, routing and callback evidence.
    for at,(fmt,action,span),count in zip(starts,PLAN,(1,2,3,3,3,4,5,5,6,6,6,7)):
        lo=start+int((at+2.2)*1e6)
        hi=start+int((at+span-.6)*1e6)
        rate="192000" if fmt in ("DTS_HD","MAT") else "48000"
        rows=[p for p in t["rows"] if lo<p[0]<hi]
        observed=[z for z in sig if lo<z[0]<hi]
        state="0, 48000" if fmt=="PCM" else "1, "+rate
        check(len(rows)>=8 and len(observed)>=4 and len(set(p[-1] for p in rows))==1 and
              all(p[1:5]==[fmt,rate,"HDMI_PORT1","1"] and p[7:10]==["0","On","0"] for p in rows) and
              all(z[2]==prior+count and z[5:7]==["1","1"] and min(map(int,z[7:9]))>0 and
                  z[9:]==[fmt,rate] for z in observed) and
              max(v for v in callbacks if v[0]<lo)[1]==state and not any(lo<u<hi for u,v in callbacks),
              "unstable playback "+fmt+" "+action)
        windows.append((fmt,action,len(rows),len(observed)))
    return dict(duration=end,driver=ident,windows=windows)

if __name__=="__main__":print(json.dumps(mixed("mixed2",cleanup(28,extended))))
