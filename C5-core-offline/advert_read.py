"""Capture stock EDID, audio state, ARC and HDMI control lists. No writes to TV."""
from core_peer import ROOT,subprocess,ssh,check,json,sys,source,stamp
from vlc_package import bundle
from pathlib import Path
import re
OUT=ROOT/"build"/"advertise"
READ=r'''
def edid_records():
    cmd="""/usr/bin/luna-send -w 3000 -n 1 luna://com.webos.service.extinputs.hdmi/getProperties '{"property":"edidInfo"}'"""
    reply=json.loads(subprocess.check_output(["/usr/bin/timeout","5","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
          stdin=subprocess.DEVNULL,stderr=subprocess.STDOUT,timeout=7))
    return reply
def identity_services():
    result={}
    for unit in SERVICES+("eim.service",):
        data=subprocess.run(["/bin/systemctl","show","-p","MainPID","-p","ActiveEnterTimestampMonotonic",unit],stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,timeout=3)
        result[unit]=data.stdout.decode().strip()
    return result
def cache_check():
    p="/var/lib/eim/edid_other_menu_cache"
    if not os.path.isfile(p):return None
    with open(p,"rb") as f:content=f.read(500000)
    return [hashlib.sha256(content).hexdigest(),os.stat(p).st_mtime_ns]
def snapshot_hdmi():
    h=values("hdmi")
    return dict(clock=CLOCK(),profile=profile_snapshot(ORIGINAL),ports=[port_bytes(i).hex() for i in range(1,5)],
                edid=edid_records(),services=identity_services(),cache=cache_check(),
                link=[h.get(k) for k in ("HDMIConnected","AudioData","N","CTS")],
                absent=audio_absent(),row=read_state(),menu=sound_items(),front=foreground())
'''
def base():
    s=bundle(False).decode('ascii').split('notify("base",preflight())')[0]
    s+=source("setting_read.py").split("def choices(")[0]
    s+=source("input_switch_tv.py").split("def menu_check(")[0].replace('"getAppInfo","launch"','"getAppInfo"')
    digest=source("profile_read.py").split("def edid_digest(port):")[1].split("def db_digest(")[0]
    s+="\ndef port_bytes(port):"+digest.replace('hashlib.sha256(b[:n]).hexdigest()','b[:n]')+READ
    check(not any(k in s for k in ("setConfigs","updateEdid","setSystemSettings",'"launch"',"restart","invoke_package")),"read scope")
    return s
def run(pipe,pin,tag):
    check(re.fullmatch(r'[a-z0-9-]{1,20}',tag),"name")
    OUT.mkdir(parents=True,exist_ok=True)
    s=base()+"\nsystem_check()\nprint(json.dumps(snapshot_hdmi()))\n"
    compile(s,"<monitor>","exec")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=s.encode("ascii"),timeout=25))
    r['utc']=stamp()
    with (OUT/(tag+".json")).open('x') as f:json.dump(r,f,indent=2)
    print(r['row'],r['front'],r['absent'],r["cache"],r['services'])
    print(r['profile']['ports'])
    print(str(r["edid"])[:680])
if __name__=="__main__":run(*sys.argv[1:])
