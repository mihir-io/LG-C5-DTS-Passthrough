"""Read only the C5 Deep Color settings, including any current webOS selector."""
from advert_read import base,check,re,stamp,OUT,sys,subprocess,json,ssh
DEEP=r'''
def colors():
    out={}
    for cat in ("other","picture"):
        raw=sound_call("getSystemSettings",dict(category=cat))
        out[cat]={k:v for k,v in raw.get("settings",{}).items()
                  if re.search("deep.?colou?r|hdmiMode|HDMI[1-4]Mode|uhdHDMI",k,re.I) and "autostatus" not in k.lower()}
    return out
def describe_colors():
    state=colors()
    meta={}
    for cat,vals in state.items():
        keys=sorted(set(vals)|{"uhdDeepColor","uhdDeepColor8kHDMI3","uhdDeepColorHDMI3"})
        d=sound_call("getSystemSettingDesc",dict(category=cat,keys=keys))
        meta[cat]=[{k:v for k,v in z.items() if k in ("key","category","dimension","ui","vtype","dbtype","values")}
                   for z in d.get("results",[]) if "hdmi3" in z.get("key","").lower() or "hdmi" not in z.get("key","").lower()]
    ports={}
    for i in (1,2,3,4):
        key="hdmi"+str(i)
        ports[key]=sound_call("getSystemSettings",dict(category="other",keys=["uhdDeepColor"],dimension={"gameInput":key}))
    return dict(front=foreground(),settings=state,meta=meta,ports=ports)
'''
def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"tag")
    b=base()+"\n"+DEEP+"\nsystem_check()\nprint(json.dumps(describe_colors()))\n"
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode("ascii"),timeout=28))
    r["utc"]=stamp()
    with (OUT/("deep-"+tag+".json")).open("x") as f:json.dump(r,f,indent=2)
    print(r["front"],r["settings"],r["ports"])
if __name__=="__main__":run(*sys.argv[1:])
