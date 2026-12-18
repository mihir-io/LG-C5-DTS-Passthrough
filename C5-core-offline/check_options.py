"""Offline checks of the C5's menu transition logic against the recorded controls."""
from types import SimpleNamespace as S
from option_resident import prepare, PROFILES, source_for
from fedora_probe import check, get, TRIAL, STOCK
from option_probe import observer, TESTS

def simulate(b,key,name,case,*,recording=None,profiles=PROFILES,tests=TESTS):
    t=get("fed-opt-"+name)["tv"] if recording is None else recording
    stamps={k:at for at,k,value in t["events"]}
    data={}
    s=S(clock=t["switch"],pins=(1,1),on=True,ports=None,block=TRIAL,actions=[],events=[],
        count=3,menu=("external_arc","passThrough","on","bitstream"))
    def snapshot(st,trial):
        check(s.menu==g["NORMAL"] and s.ports[3][0]=="On" and s.pins==(1,1),"unverified output")
        if case=="unstable":raise ValueError("unconfirmed receiver")
        return s.clock,dict(templates=[])
    def request(st,data,job):
        check(job.get("reduced") in profiles[key] and s.menu==g["NORMAL"] and
              s.block==STOCK and s.pins==(1,1),"invalid request")
        job["sent"]=s.clock
        s.actions.append(s.clock)
        s.block=TRIAL
    def log(st,data,k,v):s.events.append((s.clock,k,v))
    g=dict(CLOCK=lambda:s.clock,JOIN_CANARY=list(s.menu[:3]),statnum=lambda k:s.count,require=check,
           cable_levels=lambda:s.pins,foreground=lambda:"HDMI3",HDMI_THREE="HDMI3",
           FED_ORIG=STOCK,FED_TRIAL=TRIAL,edid_digest=lambda p:s.block,check_join_snapshot=snapshot,
           output_ports=lambda:s.ports,sleep_note=log,update_return=request,NATIVE=["new"],
           subprocess=S(SubprocessError=Exception),REF={"menu":{}},sound_items=lambda:{})
    if recording is not None:
        # A stock PCM control has no module and hence no sampler baseline.
        import threading
        g["sampler"]=S(lock=threading.Lock(),baseline=None)
    exec(b[b.index("def rejoin_when_ready"):b.index("def idle_sample(")],g)
    exec(b[b.index("OPTION_EDID="):b.index("def resident_sample(")],g)
    g["read_option"]=lambda:s.menu
    st=dict(selected="3",identity=1,trial_seen=s.clock,menu=list(s.menu[:3]),previous_detail={"hd_status_accepts":3})
    rows=t["rows"]
    if recording is not None:
        # Allow simulated rejoin checks to finish after the last PCM sample.
        # This synthetic hold is never a measurement of the device timing.
        check(rows[-1][8:10]==["On","0"] and t["port_state"][-1][2][2]==STOCK,"hold condition")
        rows=rows+[[rows[-1][0]+k*150000,*rows[-1][1:]] for k in range(1,31)]
    for row in rows:
        s.clock=row[0]
        if s.clock<stamps["request"]:
            st["trial_seen"]=s.clock
            continue
        if s.clock<stamps["return"]:
            d=dict(t["options_before"])
            k,o,target=tests[key]
            d[k]=target
            s.menu=tuple(d[k] for k in ("soundOutput","soundOutputDigital","eArcSupport","inputAudioFormatHDMI3"))
        else:s.menu=g["NORMAL"]
        _,s.ports,ports=next(x for x in reversed(t["port_state"]) if x[0]<=s.clock)
        if not s.actions:
            s.block=ports[2] if s.clock>=t["events"][1][0]+800000 else TRIAL
            if case=="restored" and s.clock>=stamps["return"]+1000000:s.block=TRIAL
        if case=="interrupted" and s.clock>=stamps["return"]:s.pins=(0,1)
        if case=="acceptance" and st.get("option"):
            s.count+=1
            try:g["options_idle"](st,data,row,{"hd_status_accepts":s.count})
            except ValueError as exc:
                check("acceptance" in str(exc) and not s.actions,"incorrect refusal")
                return
            raise ValueError("accepted stray DTS")
        g["options_idle"](st,data,row,{"hd_status_accepts":s.count})
    check(len(s.actions)==int(case=="normal") and s.events and
          (s.events[-1][1]=="rejoined")== (case in ("normal","restored")),"option "+key+" "+case)

if __name__=="__main__":
    b=prepare()[0].decode("ascii")
    for key,name in (("inpcm","in0"),("outpcm","out0"),("earc","arc0"),("speaker","spk0")):
        for case in ("normal","restored","interrupted","unstable","acceptance"):
            simulate(b,key,name,case)
        print(key,"passed")
    for key in TESTS:
        for c in ("DTS","DTS_HD"):
            observer(c,key)
            source_for(c,key)
