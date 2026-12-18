"""Only local data files. Read the HDMI and sound menu values exposed by webOS."""
from advert_read import base, check, json, re, OUT, stamp, subprocess, sys, ssh

READ = r'''
system_check()
view = dict(front=foreground(), route=read_state(), stock=audio_absent(), categories={}, options={})
for cat in ("sound", "other", "picture"):
    try:
        a=sound_call("getSystemSettings",{"category":cat})
        v={k:x for k,x in a.get("settings",{}).items() if
           re.search(r"^(simplink|gameOptimizationHDMI3|uhdDeepColorHDMI3|444BypassHDMI3|hdmiPcMode|pcMode)",k,re.I)
           or (cat=="sound" and re.search("inputAudioFormatHDMI|avSync|soundout|earc|hdmiArcMode",k,re.I))}
        view["categories"][cat]={k:z for k,z in v.items() if len(str(z))<250 and
                                    not re.search("name|address|device.?id",k,re.I)}
    except Exception as e:view["categories"][cat]=type(e).__name__
for group in GROUPS:
    cat,keys=group
    for k in keys:
        v=sound_call("getSystemSettingValues",dict(category=cat,key=k))
        view["options"][k]={t:v[t] for t in ("returnValue","values","vtype","errorText") if t in v}
    val=sound_call("getSystemSettingDesc",{"category":cat,"keys":keys})
    view.setdefault("meta",{})[cat]=[{k:v for k,v in z.items() if k in
        ("key","dbtype","dimension","category","ui","valueCheck","volatile","vtype")} for z in val.get("results",[])]
print(json.dumps(view))
'''
def run(pipe,pin,tag):
    check(re.fullmatch(r'[a-z0-9-]+',tag),"tag")
    groups=[("sound",["soundOutput","soundOutputDigital","eArcSupport","prevSoundOutput"])]
    if tag!="discover":
        old=json.loads((OUT/"options-discover.json").read_text())
        for cat,x in old["categories"].items():
            if not isinstance(x,dict):continue
            ks=[k for k in x if re.fullmatch("inputAudioFormatHDMI3|avSync(Bypass(Input)?|Spdif)?|simplinkEnable|uhdDeepColorHDMI3|444BypassHDMI3|gameOptimizationHDMI3", k, re.I)
                and not re.search("sync.?device|name|label",k,re.I) and re.fullmatch("[a-zA-Z0-9_]+",k)]
            if cat=="sound":groups[0][1].extend(ks[:16])
            elif ks:groups.append((cat,ks[:9]))
    b=base()+"\nGROUPS="+repr(groups)+"\n"+READ
    check("setSystemSettings" not in b and "setConfigs" not in b,"read only")
    data=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode("ascii"),timeout=55))
    data["utc"]=stamp()
    with (OUT/("options-"+tag+".json")).open("x") as f:json.dump(data,f,indent=2)
    print(data["front"],data["route"],data["stock"])
    print(data["categories"])
    for k,v in data["options"].items():
        m=v.get("values",{})
        print(k,[(x.get("value"),x.get("active")) for x in m["arrayExt"]] if "arrayExt" in m else str(m)[:175])
    print(str(data["meta"])[:820])
if __name__=="__main__":run(*sys.argv[1:])
