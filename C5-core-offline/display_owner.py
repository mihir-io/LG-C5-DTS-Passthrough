"""Run the previously checked C5 driver with measured display-capability transitions."""
from fedora_probe import get, source, check, program, STOCK, TRIAL, sys
from fedora_resident import owner,once
from earc_option import handshake
from advert_sim import OLD,NEW,SPEAKER,sha
from renew_source import automatic_player
from pathlib import Path

def with_audio(b,old=OLD,new=NEW):
    """For comparison only. Preserve CTA detailed timings in the 256-byte profile."""
    check(b[:8]==bytes.fromhex("00ffffffffffff00") and len(b) in (256,512) and
          len(b)==(b[126]+1)*128 and all(not sum(b[n:n+128])%256 for n in range(0,len(b),128)),"EDID")
    n,=[o for o in range(128,len(b),128) if b[o]==2]
    s=b[n:n+128]
    i=4
    data=[]
    check(s[1]==3 and 4<s[2]<=127,"CTA")
    while i<s[2]:
        j=i+1+(s[i]&31)
        check(j<=s[2],"block")
        data.append(s[i:j].hex())
        i=j
    check([a for a in data if int(a[:2],16)>>5==1]==[old] and
          [a for a in data if int(a[:2],16)>>5==4]==[SPEAKER],"audio descriptors")
    data[data.index(old)]=new
    body=bytes.fromhex("".join(data))
    payload=s[:2]+bytes([4+len(body),s[3]])+body+s[i:127].rstrip(b"\x00")
    check(len(payload)<=127,"capacity")
    payload=payload.ljust(127,b"\x00")
    return b[:n]+payload+bytes([-sum(payload)%256])+b[n+128:]

def profiles():
    out={}
    for key,tag,state in (("deep","deep0",("on","off")),("game","game000",("off","4k"))):
        r=get("fed-disp-"+tag)
        t=r["tv"]
        values={k:v for ts,k,v in t["events"]}
        v=values["target"]["port"]
        b=bytes.fromhex(values["away_bytes"])
        alt=with_audio(b)
        check(t["codec"]=="PCM" and not (r["errors"] or t["errors"] or t["instance"] or t["guard"] or t["menu_owner"])
              and t["display_before"]==t["display_after"] and (v["gameOptimization"],v["uhdDeepColor"])==state
              and {p[3] for p in t["signal"]}=={STOCK,sha(b)} and t["after"]["ports"][2]==STOCK
              and t["before"]["cache"][0]==t["after"]["cache"][0] and with_audio(alt,NEW,OLD)==b,"display control")
        out[key]=(state,sha(b),sha(alt))
    return out

def assemble_display():
    base,ref=handshake()
    b=base.decode("ascii")
    # webOS rewrites its menu cache during a video change. Continue comparing
    # its full contents by hash. The observer retains the real file times.
    c=ref["cache"]
    check(c[0]==get("display-pre")["cache"][0] and len(c[0])==64,"cache baseline")
    b=once(b,"return [hashlib.sha256(content).hexdigest(),os.stat(p).st_mtime_ns]",
             'return hashlib.sha256(content).hexdigest()')
    b=once(b,repr(c),repr(c[0]))
    b=once(b,"def resident_sample(","\nDISPLAY_NORMAL=('on','4k')\nDISPLAY_PROFILES="+repr(profiles())+
           "\n"+source("display_route_tv.py")+"\ndef resident_sample(")
    b=once(b,"    if options_idle(st,data,row,counters):return",
           "    if display_idle(st,data,row,counters):return\n    if options_idle(st,data,row,counters):return")
    b=once(b,'    if "option" in st:\n        require(job is st["option"]',
             '''    if "display" in st:
        require(job is st["display"] and display_choice()==DISPLAY_NORMAL and
                job.get("alternate") in DISPLAY_PROFILES[job["mode"]][1:] and read_option()==NORMAL
                and cable_levels()==(1,1) and statnum("hd_status_accepts")==job["count"],"display moved")
    if "option" in st:
        require(job is st["option"]''')
    check(all(b.count(k)==base.count(k.encode()) for k in
            ("setSystemSettings","setConfigs","updateEdid","service_update(","insmod",'"launch"'))
          and source("core_session.py") in b and '"restart"' not in b,"display scope")
    compile(b,"<display changes>","exec")
    return b.encode("ascii"),ref

def playback(codec,mode):
    if mode=="pc":return automatic_player(codec)
    _,stock,extended=profiles()[mode]
    b=automatic_player(codec).decode("ascii")
    b=b[:b.index("EXPECTED=")]+"ALTERNATE="+repr(extended)+"\nEXPECTED="+repr((sha(b""),STOCK,stock,extended,TRIAL))+b[b.index("\n",b.index("EXPECTED=")):]
    b=once(b,"def wait_edid():","def wait_edid(previous):\n    global EDID")
    b=once(b,"if val!=EDID:\n            seen=None",'''if val==previous or val not in (ALTERNATE,PRIMARY) or (previous==ALTERNATE and val!=PRIMARY):
            seen=None
        elif val!=EDID:
            EDID=val
            seen=now''')
    b=once(b,"elif now-seen>=1.2:","elif now-seen>=4.8:")
    b=once(b,"if main() and wait_edid():main()",'''PRIMARY=EDID
    if main():
        # A transition may go directly to the stock block and then to the
        # original DTS block. Treat a restored primary as a new stream too.
        if wait_edid(None) and main() and EDID==ALTERNATE and wait_edid(ALTERNATE):main()''')
    check(b.count('cmd=["aplay"')==1 and b.count("device()")==3 and "updateEdid" not in b,"player scope")
    compile(b,"<Fedora display return>","exec")
    return b.encode("ascii")
if __name__=="__main__":owner(*sys.argv[1:],prepare=assemble_display)
