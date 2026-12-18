"""Capture only C5 display settings, selectors and the HDMI 3 icon. No writes."""
from advert_read import base,OUT,ssh,stamp,re,json,sys,check,subprocess
READ=r'''
def devices():
    cmd="/usr/bin/luna-send -w 2000 -n 1 luna://com.webos.service.eim/getAllInputStatus '{}'"
    x=subprocess.run(["/usr/bin/timeout","4","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
    data=json.loads(x.stdout)
    out={"keys":list(data)}
    if "errorText" in data:out["error"]=str(data["errorText"])[:140]
    for key,items in data.items():
        if isinstance(items,list):
            for it in items:
                if isinstance(it,dict) and any(isinstance(v,str) and v.lower() in ("hdmi_3","hdmi3","hdmi 3","com.webos.app.hdmi3") for v in it.values()):
                    out[key]=dict(properties=list(it),settings={k:v for k,v in it.items() if re.fullmatch("id|port|label|icon|appId|inputId|deviceType|deviceName|inputType|connected|isPC|inputPort|iconName|forceIcon|iconPrefix|chosen|modified|hdmiPlugIn|hdmiSignalExist",k,re.I)})
    return out

def display_snapshot():
    x={"front":foreground(),"icon":devices()}
    groups={"other":["uhdDeepColor","gameOptimization","hdmiPcMode","444Bypass","444BypassHDMI3"],
            "picture":["pcMode","pictureMode","gameMode","gameOptimization"],
            "sound":["soundMode","avSyncBypassInput","soundOutputDigital","inputAudioFormatHDMI3"]}
    for cat,keys in groups.items():
        d=sound_call("getSystemSettingDesc",dict(category=cat,keys=keys))
        x[cat]=dict(desc=[{k:v for k,v in item.items() if k in ("key","category","dbtype","dimension","vtype","volatile","valueCheck","ui","values") and len(str(v))<620} for item in d.get("results",[])])
        info=sound_call("getSystemSettings",dict(category=cat))
        x[cat]["values"]={k:v for k,v in info.get("settings",{}).items() if k in keys or re.search("hdmi.*pc|pcmode|gameoptim|gameinput|444by|input.*icon|input.*type|game.*hdmi3",k,re.I)}
    x["ports"]={i:sound_call("getSystemSettings",dict(category="other",keys=["uhdDeepColor","gameOptimization"],dimension={"gameInput":"hdmi"+str(i)})) for i in range(1,5)}
    return x
'''
def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"tag")
    b=base()+READ+"\nsystem_check()\nprint(json.dumps(display_snapshot()))\n"
    check("setSystemSettings" not in b and "setConfigs" not in b,"read only")
    x=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode("ascii"),timeout=35))
    x["utc"]=stamp()
    with (OUT/("dispmenu-"+tag+".json")).open("x") as f:json.dump(x,f,indent=2)
    print(x["front"],x["icon"],x["ports"][str(3)])
    for group in ("other","picture","sound"):
        print(group,x[group]["values"])
        for item in x[group]["desc"]:
            print(item["key"],item.get("dimension"),item.get("dbtype"),item.get("ui"),str(item.get("values"))[:225])
if __name__=="__main__":run(*sys.argv[1:])
