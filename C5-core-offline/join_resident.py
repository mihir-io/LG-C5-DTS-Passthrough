"""C5 HDMI 3 physical reconnection supervisor. No source or menu control here."""
from renew_resident import prepare,owner,source,once,check,sys
from fedora_probe import OUT,re,json,get,profile
from advert_sim import replace,sha,NEW
from join_reset import RESTORE

def native_profile(ref):
    # Reconstruct the alternate records from the saved original audio blocks.
    # Only ports 2 and 3 change when the OREI returns with HDMI 3 selected.
    state=get("join-read-live1")["ctrl"]
    cfg=profile(ref)
    variant=NEW.replace("675400","670400")
    proposed=[NEW,variant,NEW,variant]
    ports=list(cfg["ports"])
    ports[1]=sha(replace(bytes.fromhex(ref["ports"][1]),ref["profile"]["templates"][1],variant))
    ctrl=sorted(state["edid"]["data"],key=lambda z:z["inputPort"])
    check(state["ports"]==ports and state["templates"]==proposed and
          all(state[k]==v for k,v in cfg.items() if k not in ("ports","templates")) and
          [z["inputPort"] for z in ctrl]==[1,2,3] and
          all(z["ctrlType"]==2 and z["sadb"]=="835f0000" for z in ctrl) and
          [z["sads"] for z in ctrl]==[ref["profile"]["templates"][0],variant,NEW],"native capabilities")
    return dict(NATIVE=proposed,NATIVE_PORTS=ports,NATIVE_CONTROLS=ctrl)

def build_join():
    original,ref=prepare()
    text=original.decode("ascii")
    constants="".join(k+"="+repr(v)+"\n" for k,v in native_profile(ref).items())
    s=once(text,"def resident_sample(",constants+source("join_route_tv.py")+"\ndef resident_sample(")
    # The profile owner may need a new stock eARC handshake after the model and
    # driver have both rolled back. No sound setting command runs in the sampler.
    s=once(s,"def only_when_unloaded():",RESTORE+"\ndef only_when_unloaded():")
    marker='            r["final"]=stable_port(FED_ORIG)'
    s=once(s,marker,'''            if r.get("model_restored") and arc_template()==NATIVE:
                only_when_unloaded()
                cleanup=restore_templates(baseline,HOME)
                r["templates_reset"]=[cleanup["start"],cleanup["restored"],cleanup["alarm"]]
                require(cleanup["restored"] and not cleanup["alarm"],"eARC recovery")
'''+marker)
    s=once(s,'    row=active_row(row)\n    key=(row[1]',
       '''    if idle_sample(st,data,row,counters):return
    if st.get("menu") and application_idle(st["selected"],st["menu"]):
        # App playback is outside the HDMI path. Never interpret it as a live HDMI stream.
        if "app_idle" not in st:
            st["app_idle"]=now
            st.pop("trial_seen",None)
            st.pop("recover",None)
            sleep_note(st,data,"app idle",[st["selected"],st["menu"]])
        menu_sample(st,data,row,False)
        return
    st.pop("app_idle",None)
    row=active_row(row)
    key=(row[1]''')
    s=once(s,'port in ("1","2","3"),"unexpected input or menu"',
             'port in ("1","2","3","4","other"),"unexpected input or menu"')
    s=once(s,'    at,menu,port=result["value"]\n    require(0<=now-at',
        '''    at,menu,port=result["value"]
    if not port and "menu" in st and menu==st["menu"] and now-st["menu_at"]<3600000:
        # An empty foreground during navigation cannot authorize a port update.
        st["selected"]="other"
        st["refresh"]=True
        return
    require(0<=now-at''')
    s=once(s,'require(now-w["start"]<16000000 and all(',
             'require((getattr(self,"detached",False) or now-w["start"]<16000000) and all(')
    s=once(s,'                require(cmd==b"K\\n" and pending,"invalid player message")',
       '''                if resident and pending and cmd in (b"A\\n",b"B\\n"):
                    permit_rejoin(tracker,cmd)
                    cmd=b"K\\n"
                require(cmd==b"K\\n" and pending,"invalid player message")''')
    check(source("core_session.py") in s and s.count("service_update(")==4 and
          s.count("setConfigs")==1 and s.count("updateEdid")==1 and
          RESTORE in s and s.count("setSystemSettings")==1 and s.count("restore_templates(")==2 and
          not any(k in s for k in ('"launch"','"restart"',"invoke_package(folder,flag,"))
          and s.split("vlc_trial(VideoSession(")[1]==text.split("vlc_trial(VideoSession(")[1],"resident scope")
    compile(s,"<join>","exec")
    return s.encode("ascii"),ref

class Confirmations:
    """Forward each operator confirmation once, through the existing heartbeat."""
    def __init__(self,tag):
        check(re.fullmatch("auto[0-9]+",tag),"tag")
        self.root=OUT/("fed-"+tag+".active")
        self.waiting=None
        self.consumed=set()
        self.log=self.root.with_suffix(".transitions")
        check(not self.log.exists() and not any(self.root.with_suffix("."+k+"-"+v).exists()
              for k in ("active","orei") for v in ("ready","on")),"new session needed")
    def event(self,record):
        at,event,detail=record
        with self.log.open("a") as f:f.write(json.dumps(record)+"\n")
        if event=="detached":
            self.waiting=detail[0]
        if event=="rejoined":
            k=detail[0]
            check(k in self.consumed and k==self.waiting,"missing confirmation")
            self.root.with_suffix("."+k+"-ready").write_text(json.dumps(detail))
            self.waiting=None
    def tick(self):
        k=self.waiting
        if k and k not in self.consumed:
            path=self.root.with_suffix("."+k+"-on")
            if path.is_file() and path.read_text()==self.root.read_text():
                self.consumed.add(k)
                return {"active":b"A","orei":b"B"}[k]
        return b"K"
if __name__=="__main__":owner(*sys.argv[1:],prepare=build_join,handshake=Confirmations(sys.argv[3]))
