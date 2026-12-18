"""Guarded standalone LG model-key check before coupling to the EIM session."""
from advert_live import program,check,json,BASE,status,safe_input,OUT,source,sys,subprocess,ssh
from core_peer import LINK
from vlc_package import OUT as CUE
def support():
    previous=json.loads((CUE/"dts-matprofile-25.json").read_text())
    trial=previous["profile"]["temporary"]["db"]
    check(previous["end"]["restored"] and previous["end"]["db_check"]==
          {"configd_db.json":"unchanged","configd_factory_db.json":"expected bytes"},"reference")
    return "\nCHANGED_DB="+repr(trial)+"\n"+source("resident_model_tv.py")
BODY=r'''
def model_test():
    for sig in (signal.SIGHUP,signal.SIGPIPE,signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,signal.SIG_IGN)
    system_check()
    pre=snapshot_hdmi()
    confirm(pre)
    model_prepare()
    r=dict(before=pre,samples=[],errors=[])
    alarm=model_alarm(30)
    try:
        model_on(r)
        for i in range(3):
            time.sleep(.85)
            x=controls()
            x["filtered"]=luna_audio("getARCState").get("earcCapability")
            x["row"]=read_state()
            r["samples"].append(x)
            require(x["db"]==CHANGED_DB and x["services"]==REF["services"] and x["absent"],"state")
    except BaseException as e:r["errors"].append(str(e)[:100])
    finally:model_end(alarm,r)
    time.sleep(3)
    r["after"]=snapshot_hdmi()
    return r
print(json.dumps(model_test()))
'''
def run(pipe,pin,tag):
    check(tag in ("model1","model2"),"name")
    dest=OUT/(tag+".json")
    check(not dest.exists() and status()==BASE and safe_input()==LINK,"Onn state")
    s=program(1,"hold","resident-pre")[0].split("def observe_for(")[0]
    s=s[:s.index("def service_update(")]+s[s.index("def dynamic_target("):]
    s+=support()+BODY
    check(not any(k in s for k in ('"restart"','"launch"',"updateEdid","setSystemSettings")),"only model")
    compile(s,"<model>","exec")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=s.encode(),timeout=58))
    dest.write_text(json.dumps(r,indent=2))
    b=r["before"]
    print("Alarm",r["alarm"],"restored",r["model_restored"],r["errors"])
    for x in r["samples"][-1:]:
        print(x["config"],x["filtered"],[k for k in ("db","ports","connected","templates") if x[k]!=b["profile"][k]],
              [p[:10] for p in x["ports"]],x["row"][1:6])
    print("Baseline differences",[k for k in b if k not in ("clock","row","link") and b[k]!=r["after"][k]],r["after"]["row"])
    print(safe_input(),status())
if __name__=="__main__":run(*sys.argv[1:])
