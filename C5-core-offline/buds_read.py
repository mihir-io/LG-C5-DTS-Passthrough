"""Read the C5's current A2DP and HDMI state. Do not record addresses or other device names."""
from advert_read import base,OUT,ssh,stamp,re,json,sys,check,subprocess
BT_READ=r'''
BT="com.webos.service.bluetooth2"
BUDS="Test Buds3 Pro"
def bt_read(service,method,data=None):
    require(service in (BT,"com.webos.service.audio","com.webos.audio","com.webos.service.bluetooth","com.webos.service.btaudiosrc") and
        method.split("/")[-1].startswith(("get","list")),"query")
    cmd="/usr/bin/luna-send -w 1800 -n 1 luna://"+service+"/"+method+" "+shlex.quote(json.dumps(data or {},separators=(",",":")))
    out=subprocess.run(["/usr/bin/timeout","4","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
    try:return json.loads(out.stdout)
    except ValueError:return {"returnValue":False,"errorText":"No JSON reply"}
def matches(d):
    return any(isinstance(s,str) and s.replace("\u2019","'").casefold()==BUDS.casefold() for s in [d.get(k) for k in ("name","deviceName","alias","deviceAlias")])
def bt_masks(x):
    if isinstance(x,list):return [bt_masks(k) for k in x if not isinstance(k,dict) or not any(p in k for p in ("address","deviceAddress","deviceName","name")) or matches(k)]
    if isinstance(x,dict):
        return {k:bt_masks(v) if k not in ("name","alias","deviceName","deviceAlias","address","deviceAddress","adapterAddress","adapterName","path","macAddress","manufacturerData","serviceData") else ("target" if matches(x) else "other") for k,v in x.items()}
    if isinstance(x,str):
        if re.search(r"([A-Fa-f0-9]{2}:){5}[A-Fa-f0-9]{2}",x):return "<private>"
        return x[:160]
    return x
def buds_read():
    x={"front":foreground(),"row":read_state(),"menu":sound_items(),"outputs":choices("soundOutput"),"absent":audio_absent()}
    dev=bt_read(BT,"device/getStatus").get("devices",[])
    targets=[v["address"].lower() for v in dev if matches(v) and v.get("paired")]
    for m in ("getPairedDevices","getConnectedDevice"):
        obj=bt_read("com.webos.service.btaudiosrc",m)
        for item in obj.get("devices",[]):
            if item["address"].lower() in targets:
                x["bud"]=dict(address_matches=True, name_matches=matches(item),state=item.get("state"),kind=item.get("type"),name_length=len(item.get("name","")),display=item.get("display"))
                x["a2dp"]=bt_masks(bt_read(BT,"a2dp/getStatus",dict(address=item["address"])))
                x["id"]=hashlib.sha256(item["address"].lower().encode("ascii")).hexdigest()
        x[m]=bt_masks(obj)
        for k,v in obj.items():
            if isinstance(v,list):x[m+"-"+k]=[len(v),list(v[0]) if v and isinstance(v[0],dict) else None]
    v=sound_call("getSystemSettings",{"category":"sound"})["settings"]
    x["btsettings"]=[k for k in v if re.search(r"bluetooth|^bt|wisa|wireless",k,re.I)]
    for s,m in [(BT,"device/getStatus"),(BT,"adapter/getStatus"),("com.webos.service.audio","getSoundOutput")]:
        d=bt_read(s,m)
        if "devices" in d:
            x[m]=[(matches(y),y.get("paired"),y.get("connectedProfiles"),y.get("classOfDevice"),y.get("name") if re.search(r"buds|test",y.get("name",""),re.I) else "other",[c.get("mnemonic") for c in y.get("serviceClasses",[]) if isinstance(c,dict)]) for y in d["devices"]][:6]
        if "adapters" in d:x["radio"]=[{k:y.get(k) for k in ("powered","discovering","pairable","profiles","adapterState")} for y in d["adapters"]]
        x[s+"_"+m]=bt_masks(d)
    return x
def bt_apps():
    r={}
    for p in ("/usr/palm/applications","/usr/palm/services","/usr/share/luna-service2/services","/usr/share/luna-service2/system-services","/usr/share/dbus-1/system-services","/usr/share/luna-service2/api-permissions.d"):
        if os.path.isdir(p):r[p]=[a for a in os.listdir(p) if re.search("blue|btaudio|btmanager|soundout|soundsettings|deviceconnector|settings$|settingsapp|headphone",a,re.I)]
    q=bt_read(BT,"device/getStatus")
    r["targets"]=[dict(target=matches(y),paired=y.get("paired"),kind=y.get("typeOfDevice"),remote=y.get("name","").startswith("LGE MR")) for y in q.get("devices",[]) if y.get("paired")]
    for svc in ("btaudiosrc","bluetooth2"):
        obj=json.loads(raw("/usr/share/luna-service2/api-permissions.d/com.webos.service."+svc+".api.json"))
        paths=sorted(set(p.split("/",1)[-1] for methods in obj.values() for p in methods if svc=="btaudiosrc" or re.search("/a2dp/|/device/get|/adapter/get",p)))
        for i in range(0,len(paths),22):r[svc+str(i)]=paths[i:i+22]
    for sub in ("device/getStatus","adapter/getStatus"):
        d=bt_read(BT,sub)
        r[sub]=list((d.get("adapters") or d.get("devices") or [{}])[0])
    return r
'''
def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"tag")
    code=base()+"\ndef choices("+open("setting_read.py").read().split("def choices(")[1].split("def sound_snapshot(")[0]+BT_READ+"\nsystem_check()\nprint(json.dumps("+("bt_apps()" if tag.startswith("apps") else "buds_read()")+"))\n"
    check(not any(k in code for k in ("setSystemSettings","setConfigs","/connect","/disconnect","/pair")),"read only")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=code.encode("ascii"),timeout=34))
    r["utc"]=stamp()
    with (OUT/("buds-read-"+tag+".json")).open("x") as f:json.dump(r,f,indent=2)
    for k,v in r.items():print(k,str(v)[:960])
if __name__=="__main__":run(*sys.argv[1:])
