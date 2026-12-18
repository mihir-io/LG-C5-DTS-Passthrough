"""Bind historical HDMI 3 fixtures to an independently checked C5 boot."""
from arc_stock import fedora_endpoint
from firmware import check
import ast, json, re
import fedora_probe as f
import fedora_resident as resident
from rust_earc import prepared
from rust_host import once
from arc_live import resume_nhk
from timing_probe import monitor, reopen, active
from mixed_probe import mixed_observer,mixed_program

def reference(tag):
    data=f.get(tag)
    old=f.get("timing-pre")
    check(all(data[k]==old[k] for k in ("profile","ports","front","absent")),"eARC receiver or topology")
    check(data["row"][1:3]==["PCM","48000"] and data["row"][7:10]==["0","On","0"]
          and data["link"][:2]==["1","1"] and min(map(int,data["link"][2:]))>0,"PCM")
    check(data["cache"][0]==old["cache"][0] and data["menu"]["prevSoundOutput"] in
          ("tv_speaker","tv_external_speaker","external_arc") and
          dict(data["menu"],prevSoundOutput=old["menu"]["prevSoundOutput"])==old["menu"],"menu or cache")
    check(set(data["services"])==set(old["services"]) and all(
        re.fullmatch(r"MainPID=[1-9]\d*\nActiveEnterTimestampMonotonic=[1-9]\d*",v)
        for v in data["services"].values()),"service identity")
    return data

def boot(program,ref):
    s=program.decode("ascii")
    line,=[l for l in s.splitlines() if l.startswith("REF=")]
    old=ast.literal_eval(line[4:])
    # Only per-boot process identities, output history and cache timestamp
    # are variable. Keep the measured receiver, profile database and EDID pins.
    if "profile" in old:check(old["profile"]==ref["profile"],"profile mismatch")
    old["services"]=ref["services"]
    old["menu"]=ref["menu"]
    if isinstance(old.get("cache"),list):old["cache"]=ref["cache"]
    s=once(s,line,"REF="+repr(old))
    compile(s,"<current C5>","exec")
    return s.encode("ascii")

def owner_code(ref):
    b,_=prepared()
    return boot(b,ref),ref

def init():
    frames=resume_nhk()
    actual=f.status()
    check(actual==dict(f.BASE,formats="5,6,7,8,29,14") or actual==f.BASE,"unexpected Android state")
    # Local observer expectation only. No Android preferences are written.
    f.BASE=resident.BASE=actual
    check(f.safe_input()==f.LINK,"HDMI 1 signal profile")
    print("NHK",frames,flush=True)

def after(tag):
    info=[f.status(),resume_nhk(),f.safe_input()]
    info[0]=f.status()
    out=f.OUT/("rust-nhk-"+tag+".json")
    with out.open("x") as stream:json.dump(info,stream)
    print("NHK return",info,flush=True)

def start_owner(pipe,pin,tag,ref_tag):
    init()
    ref=reference(ref_tag)
    try:resident.owner(pipe,pin,tag,prepare=lambda:owner_code(ref))
    finally:after(tag)

def run_one(pipe,pin,tag,ref_tag,owner,codec,mode):
    init()
    ref=reference(ref_tag)
    active(owner,lambda:owner_code(ref))
    if mode=="listen":
        obs=boot(f.build(codec),ref)
        player=f.program
    elif mode=="mixed":
        obs=boot(mixed_observer(),ref)
        player=mixed_program
    elif mode=="earc":
        obs=boot(monitor(codec,mode),ref)
        player=lambda c:reopen(c,500)
    else:raise ValueError("unknown route")
    def current_source(fmt):
        text=player(fmt).decode("ascii")
        if mode=="earc":
            text=once(text,'            eld=Path("/proc/asound/card2/eld#0.0").read_text()',
                      '            eld=TV_ELD.read_text()')
        b=fedora_endpoint(text)
        compile(b,"<ATI HDMI source>","exec")
        return b.encode("ascii")
    try:f.probe(pipe,pin,tag,codec,mode,owner,observer=obs,player_factory=current_source)
    finally:after(tag)
    result=f.get("fed-"+tag)
    t=result.get("tv",{})
    print("evidence",t.get("instance"),t.get("final"),t.get("profile3"),t.get("restored"),
          t.get("errors"),result["errors"],flush=True)
    check(not result["errors"] and not t["errors"] and t["guard"]==0 and
        t["restored"][1:3]==["PCM","48000"] and t["restored"][8:10]==["On","0"],"bad return")
