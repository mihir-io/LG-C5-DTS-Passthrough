"""Restore just the original speaker selection and menu history after an eARC cable loss."""
from fedora_probe import *
def go(pipe,pin,tag):
    ref=get("cable-pre")
    before=ref["menu"]
    check(before["soundOutput"]=="external_arc" and before["prevSoundOutput"]=="tv_external_speaker","profile")
    b=base()+source("setting_trip_tv.py").split("def trip_owner(")[0]+"\nREF=%r\n"%before+r'''
system_check()
def check_cable():
    require(b"link_hdmi_5v:1" in raw("/proc/lgtv-driver/hdmi_status/hdmi.p2").splitlines(),"eARC cable")
def remaining(m):
    return {k:v for k,v in m.items() if k not in ("soundOutput","prevSoundOutput")}
check_cable()
m=sound_items()
require(remaining(m)==remaining(REF),"other menu changes")
r={"original":m,"steps":[]}
if m["soundOutput"]=="tv_speaker":
    require(m["prevSoundOutput"]=="external_arc","unexpected history")
    check_cable()
    r["steps"].append([CLOCK(),"external_arc",write_menu("soundOutput","external_arc")])
for _ in range(20):
    time.sleep(.52)
    m=sound_items()
    if m.get("soundOutput")=="external_arc" and read_state()[8:10]==["On","0"]:break
r["returned"]=m
if m.get("soundOutput")=="external_arc" and m.get("prevSoundOutput") in ("external_arc","tv_speaker"):
    r["steps"].append([CLOCK(),"restore history",write_menu("prevSoundOutput",REF["prevSoundOutput"])])
    time.sleep(.8)
r.update(menu=sound_items(),row=read_state(),front=foreground(),absent=audio_absent(),
         activation=luna_audio("getARCState").get("arcActivation"))
print(json.dumps(r))
'''
    compile(b,"<restore>","exec")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode("ascii"),timeout=40))
    with (OUT/("cable-restore-"+tag+".json")).open("x") as f:json.dump(r,f)
    print(r["steps"],r["menu"],r["row"],r["front"],r["absent"],r["activation"])
    check(r["menu"]==before and r["activation"]=="eARC","route")
if __name__=="__main__":go(*sys.argv[1:])
