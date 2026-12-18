"""C5-only sound menu snapshots. Narrow the reply to relevant audio properties."""
import shlex
def sound_call(method,data):
    if method not in ("getSystemSettings","getSystemSettingValues","getSystemSettingDesc"):
        raise ValueError("method")
    return sound_luna(method,data)
def sound_luna(method,data):
    cmd="/usr/bin/luna-send -w 1600 -n 1 luna://com.webos.settingsservice/"+method+" "+shlex.quote(json.dumps(data,separators=(",",":")))
    out=subprocess.run(["/usr/bin/timeout","3","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=4)
    return json.loads(out.stdout)
def sound_items():
    a=sound_call("getSystemSettings",{"category":"sound"})
    return {k:v for k,v in a.get("settings",{}).items() if re.search(r"output|spdif|arc|optical|digital|pass.?through",k,re.I)
            and isinstance(v,(str,int,float,bool)) and len(str(v))<70}
def choices(k):
    a=sound_call("getSystemSettingValues",{"category":"sound","key":k})
    return [i["value"] for i in a.get("values",{}).get("arrayExt",[]) if i.get("active")]
def sound_snapshot():
    v=sound_items()
    return dict(utc_clock=NOW(),menu=v,state=read_state(),driver=os.path.isdir("/sys/module/earc_route"),
        prev_allowed=v.get("prevSoundOutput") in choices("prevSoundOutput"))
def show_menu():
    s=sound_items()
    print("menu",s,flush=True)
    for key in s:
        if key in ("soundOutputDigital","soundOutput","prevSoundOutput"):
            a=sound_call("getSystemSettingValues",{"category":"sound","key":key})
            print(key,str(a)[:430],flush=True)
    d=sound_call("getSystemSettingDesc",{"category":"sound","keys":["soundOutputDigital","soundOutput","prevSoundOutput"]})
    for obj in d.get("results",[]):
        print({k:v for k,v in obj.items() if k in ("key","dimension","dbtype","valueCheck","category","volatile","ui") and len(str(v))<180})
