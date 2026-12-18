"""Extend the in-memory HDMI 3 supervisor with measured menu changes. Same driver and deadlines."""
from autonomous_resident import assemble, owner, source, once, sys, check
from fedora_probe import get, STOCK
from renew_source import automatic_player, OPT
from hashlib import sha256

INPCM="d2657ccd9e908104fe6be271c4acdd364f3b24c77c777076e0fc39f26d82f5e7"
OUTPCM="08cd84dc0e43740cb014213995a46cb130e30e083e9f15ff593089e5e699f415"
PROFILES={"inpcm":(INPCM,), "outpcm":(OUTPCM,OPT), "speaker":(OUTPCM,OPT), "earc":(OUTPCM,OPT)}

def prepare():
    for key,tag in (("inpcm","in0"),("outpcm","out0"),("earc","arc0"),("speaker","spk0")):
        t=get("fed-opt-"+tag)["tv"]
        seen={v[3] for v in t["signal"]}
        check(seen=={STOCK,PROFILES[key][0]} and t["options_before"]==t["options_after"]
              and not t["errors"] and t["path"]==key and t["profile3"][0]==STOCK, "stock control")
    b,ref=assemble(False)
    s=b.decode("ascii")
    s=once(s,"def resident_sample(", "\nOPTION_EDID="+repr(PROFILES)+"\n"+source("option_route_tv.py")+
           "\ndef resident_sample(")
    s=once(s,"    if idle_sample(st,data,row,counters):return",
             "    if options_idle(st,data,row,counters):return\n    if idle_sample(st,data,row,counters):return")
    # An asynchronous settings reply can arrive one tick ahead of a hardware change.
    # Require a fresh synchronous read on the next sample before accepting a detour.
    s=once(s,'    at,menu,port=result["value"]\n    if not port',
             '''    at,menu,port=result["value"]
    if (port=="3" and st.get("selected")=="3" and st.get("menu")==JOIN_CANARY and
            menu in (["external_arc","pcm","on"],["external_arc","passThrough","off"],
                     ["tv_speaker","passThrough","on"]) and
            now-st.get("trial_seen",-5000000)<3800000 and 0<=now-at<4000000):
        st["option_pending"]=True
        return
    if not port''')
    s=once(s,'st["physical"]["mode"]=="orei" and x["ports"]==NATIVE_PORTS',
             'st.get("physical",st.get("option",{})).get("mode") in ("orei","earc","speaker") and x["ports"]==NATIVE_PORTS')
    s=once(s,'    at,menu,port=menu_result()\n    out=output_ports()\n    require(port=="3"',
             '''    if "option" in st:
        require(job is st["option"] and job.get("reduced") in OPTION_EDID[job["mode"]] and
                read_option()==NORMAL and cable_levels()==(1,1) and
                statnum("hd_status_accepts")==job["count"],"changed audio option")
    at,menu,port=menu_result()
    out=output_ports()
    require(port=="3"''')
    check(all(s.count(k)==b.count(k.encode()) for k in ("setConfigs","setSystemSettings","updateEdid",
          "service_update(",'"launch"')) and '"restart"' not in s and source("core_session.py") in s
          and s.split("vlc_trial(VideoSession(")[1]==b.decode().split("vlc_trial(VideoSession(")[1],"driver unchanged")
    compile(s,"<options supervisor>","exec")
    return s.encode("ascii"),ref

def source_for(fmt,path):
    b=automatic_player(fmt).decode("ascii")
    expected=(sha256(b"").hexdigest(),STOCK)+PROFILES.get(path,())
    left=b.index("EXPECTED=")
    b=b[:left]+"EXPECTED="+repr(expected)+b[b.index("\n",left):]
    if path in ("earc","speaker"):
        b=once(b,"now-seen>=1.2","now-seen>=10.5")
        b=once(b,"t+26","t+32")
    compile(b,"<settings source>","exec")
    return b.encode("ascii")

def phased():
    original,ref=prepare()
    b=once(original.decode("ascii"),"def options_idle(",source("speaker_window_tv.py")+"\ndef options_idle(")
    b=once(b,'    view=[current,block,row[8:10],power]',
             '    mark_speaker_phase(gap,current,block,row,power)\n    view=[current,block,row[8:10],power]')
    b=once(b,'''and all(0<=a-b<=cap for a,b,cap in
                    zip(v,self.baseline,(3,12,9,0))),"optical activity budget")''',
             '''and 0<=v[0]-self.baseline[0]<=3 and
                    0<=v[2]-self.baseline[2]<=9 and v[3]==self.baseline[3] and
                    speaker_budget(w,self.baseline,v,now),"optical activity budget")''')
    compile(b,"<speaker phases>","exec")
    return b.encode("ascii"),ref

if __name__=="__main__":owner(*sys.argv[1:],prepare=phased)
