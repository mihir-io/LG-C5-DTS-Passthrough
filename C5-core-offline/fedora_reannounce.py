"""Reapply only if LG rebuilt HDMI 3 without DTS after a confirmed menu round trip."""
from fedora_resident import *
def code(ref,identity):
    p=profile(ref)
    data=base()+source("advert_window_tv.py").split("def observe_for(")[0]
    data+="\nPORT=3\nINSTANCE=%d\nGATE=%r\nORIG=%r\nTARGET=%r\nREF=%r\n"%(identity,p,STOCK,TRIAL,
                      {k:ref[k] for k in ("services","menu","cache")})
    data+=r'''
def check_port(val):
    x=controls()
    require(x["front"]==HOME and pcm_ok(snapshot()) and not x["absent"] and
        os.stat("/sys/module/earc_route").st_ino==INSTANCE and
        all(x[k]==v for k,v in REF.items()) and x["ports"]==GATE["ports"][:2]+[val]+GATE["ports"][3:] and
        all(x[k]==v for k,v in GATE.items() if k!="ports"),"changed route")
    dynamic_target(x["edid"])
    return x
system_check()
r=dict(before=check_port(ORIG),when=CLOCK())
r["reply"]=service_update(3,BLOCKS[TRIAL],True)
time.sleep(2.8)
r["after"]=check_port(TARGET)
r["end"]=CLOCK()
print(json.dumps(r))
'''
    check(data.count("service_update(3,")==1 and all(w not in data for w in ("setConfigs","setSystemSettings",
            "invoke_package",'"restart"','"launch"')),"scope")
    compile(data,"<HDMI 3>","exec")
    return data.encode()
def run(pipe,pin,session,prev):
    check(re.fullmatch("run[0-9]+",session) and re.fullmatch("[a-z0-9-]+",prev),"label")
    destination=OUT/("fed-renew-"+prev+".json")
    b,ref=build_fed()
    last=get("fed-"+prev)["tv"]
    check(not destination.exists() and (OUT/("fed-"+session+".active")).read_text()==checked(b)
        and not (OUT/("fed-"+session+".stop")).exists(),"owner")
    check(last["instance"] and last["path"] in ("auto","optical") and not last["errors"] and not last["guard"]
        and last["returned_menu"]==ref["menu"] and last["after"]["ports"][2]==STOCK,"menu recovery")
    cmd=ssh(pipe,pin)
    check(status()==BASE and safe_input()==LINK and observe()["digest"]==STOCK,"unexpected source")
    r=json.loads(subprocess.check_output(cmd,input=code(ref,last["instance"]),timeout=20))
    r["fed"]=observe()
    r["nhk"]=[status(),moving("nhk"),safe_input()]
    with destination.open("x") as f:json.dump(r,f,indent=2)
    print("Fedora",r["fed"]["digest"],r["nhk"])
    check(r["fed"]["digest"]==TRIAL,"source readback")
if __name__=="__main__":run(*sys.argv[1:])
