"""Fault injection into copies of real observations. Never run against live audio."""
import copy, json, hashlib, gzip
from rust_replay import recordings,inputs,remote,OUT,TARGET,binary

def probes(traces):
    faults={}
    def mutate(name,tag,op):
        seq=traces[tag]
        i=next(i for i,r in enumerate(seq) if r["op"]==op)
        faults[name]=copy.deepcopy(seq[:i+1])
        return faults[name][-1]
    a="arc-switch04"
    mutate("replacement",a,"frame")["owner"]+=1
    mutate("earc_on_arc",a,"plan")["link"]["activation"]="eARC"
    mutate("other_input",a,"plan")["link"]["links"][1]="0"*64
    mutate("wide",a,"readback")["link"]["links"][2]=traces[a][2]["link"]["links"][2]
    mutate("wrong_model",a,"plan")["link"]["model"]="TrueHD"
    mutate("hd_on_arc",a,"frame")["frame"]["hdmi"][2]="DTS_HD"
    mutate("stale",a,"frame")["at"]+=310000
    mutate("regressed",a,"frame")["at"]=0
    mutate("gate",a,"stats")["stats"]["gate_open"]=0
    mutate("false_accept",a,"verify")["log"]=[]
    q=mutate("wrong_slot",a,"verify")
    q["log"]=[s.replace("matched=0","matched=1") for s in q["log"]]
    q=mutate("non_owner",a,"plan")
    q.update(op="change",to=1)
    del q["link"]
    for name in ("clock","mute","underflow","wrong_profile","clock_gap"):
        mutate(name,a,"verify")
        seq=faults[name]
        while seq[-1]["op"]!="frame":seq.pop()
        f=seq[-1]["frame"]
        if name=="clock":f["hdmi"][4]="0"
        if name=="mute":f["decoders"][0][2]="1"
        if name=="underflow":f["arc_fields"]["Underflow"]="99999"
        if name=="wrong_profile":f["edid"]="0"*64
        if name=="clock_gap":
            seq[-1]["at"]+=800000
            f["begin"]+=800000
            f["end"]+=800000
            f["outputs"][0]+=800000
    e="earc-ma05"
    for name in ("loss","duplicate","no_clock","late","unarmed","wrong_HD_rate"):
        q=mutate(name,e,"candidate")
        if name=="loss":q["route"]["cables"]=[1,0]
        if name=="duplicate":q["route"]["accepts"]+=1
        if name=="no_clock":q["route"]["clock"][3]="0"
        if name=="late":q["at"]+=1500000
        if name=="unarmed":faults[name]=[r for r in faults[name] if r["op"]!="arm"]
        if name=="wrong_HD_rate":q["route"]["hz"]="48000"
    mutate("hardware_off",e,"confirm")["route"]["hardware"]="Off"
    mutate("no_proof",e,"proof")["log"]=[]
    q=mutate("menu_expired","health-33","menu")
    q["at"]=q["since"]+5_000_000
    q=mutate("menu_retry","health-33","menu")
    q.update(retried=True,at=q["issued"]+4_000_000)
    for field,val in (("port","2"),("pins",[0,1]),("earc","Off"),("optical",["1","1","1","0"]),
                      ("profile","0"*64),("menu",["tv_speaker","passThrough","on"]),("count",0)):
        mutate("repair_"+field,"repair-37","repair")["check"][field]=val
    return faults

def run():
    probes_by_name=probes(recordings())
    data=gzip.compress(inputs(probes_by_name))
    native=remote("gzip -dc | target/release/c5-supervisor --replay",data)
    arm=remote("gzip -dc | qemu-arm target/"+TARGET+"/release/c5-supervisor --replay",data)
    assert native==arm
    replies=iter(map(json.loads,arm.splitlines()))
    report={}
    for name,seq in probes_by_name.items():
        results=[next(replies) for _ in seq]
        assert [i for i,d in enumerate(results) if d["action"]=="stop"]==[len(seq)-1],(name,results[-3:])
        report[name]=results[-1]["reason"]
    assert next(replies,None) is None
    (OUT/"faults.json").write_text(json.dumps(dict(binary=hashlib.sha256(binary()).hexdigest(),rejections=report),indent=2))
    print("Both builds stopped on the offending observation in all",len(report),"cases.")
if __name__=="__main__":run()
