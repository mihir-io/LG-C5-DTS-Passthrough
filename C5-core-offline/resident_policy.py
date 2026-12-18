"""Temporary, independently rolled back test of configd's volatile option."""
from advert_read import OUT,sys,ssh,source,subprocess,json,check
from advert_live import program
from mat_activity import status
from core_peer import BASE
from live_core import safe_input
from advert_sim import PIN

def policy_helpers():
    return r'''
def set_policy(value):
    require(value in (TRIAL,ORIGINAL),"unknown model")
    request_audio("setConfigs","config",{"configs":{KEY:value},"volatile":True})
    require(profile()==value,"policy readback")
def policy_status():
    x=controls()
    x["filtered"]=luna_audio("getARCState").get("earcCapability")
    x["clock"]=CLOCK()
    x["row"]=read_state()
    return x
def policy_return():
    set_policy(ORIGINAL)
    require(profile()==ORIGINAL,"model did not restore")
'''
BODY=r'''
def policy():
    for sig in (signal.SIGHUP,signal.SIGPIPE,signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,signal.SIG_IGN)
    system_check()
    pre=snapshot_hdmi()
    confirm(pre)
    require(hashlib.sha256(open("/usr/sbin/configd","rb").read()).hexdigest()==
        "1874c187df07ea4241ae8166409d2324072e0efd8dba2d846907fd21a1087839","different configd")
    r=dict(before=pre,samples=[],errors=[])
    a,b=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(b)
        try:
            if not (select.select([a],[],[],22)[0] and os.read(a,1)==b"D"):set_policy(ORIGINAL)
        finally:os._exit(0)
    os.close(a)
    try:
        request_audio("setConfigs","config",{"configs":{KEY:TRIAL},"volatile":True})
        for _ in range(4):
            x=policy_status()
            r["samples"].append(x)
            require(x["db"]==REF["profile"]["db"] and x["cache"]==REF["cache"] and
                    x["services"]==REF["services"] and x["front"]==HOME and x["absent"],"state changed")
            time.sleep(.95)
    except Exception as exc:r["errors"].append(str(exc)[:124])
    finally:
        try:
            policy_return()
            os.write(b,b"D")
        except Exception as exc:r["errors"].append(str(exc)[:124])
        finally:
            os.close(b)
            os.waitpid(pid,0)
    time.sleep(3)
    r["after"]=policy_status()
    return r
print(json.dumps(policy()))
'''
def run(pipe,pin,tag):
    check(tag in ("observe","again"),"probe")
    dest=OUT/("policy-"+tag+".json")
    check(not dest.exists() and status()==BASE and safe_input()==PIN[1],"baseline")
    s,_,_=program(1,"hold","resident-pre")
    s=s[:s.index("def observe_for(")]+policy_helpers()+BODY
    s=s[:s.index("def service_update(")]+s[s.index("def dynamic_target("):]
    check(not any(k in s for k in ('"restart"','"launch"',"updateEdid","setSystemSettings")),"only volatile profile")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=s.encode(),timeout=51))
    dest.write_text(json.dumps(r,indent=2))
    b=r["before"]
    print(r["errors"])
    for x in r["samples"]+[r["after"]]:
        print(x["config"],x["filtered"],[k for k in ("db","ports","connected","templates") if x[k]!=b["profile"][k]],
              [p[:10] for p in x["ports"]],x["row"][1:6])
    print("Onn",safe_input(),status())
if __name__=="__main__":run(*sys.argv[1:])
