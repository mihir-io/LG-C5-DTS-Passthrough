"""Refresh the original HDMI service cache after selecting an empty HDMI 3."""
from core_peer import check,stamp,subprocess,sys,json,ssh,status,source,BASE
from live_core import safe_input
from vlc_package import bundle,OUT
def run(pipe,pin):
    b=json.loads((OUT/"resident-pre.json").read_text())
    prior=json.loads((OUT/"resident-stock-first.json").read_text())
    check(prior["absent"] and prior["ram_clear"] and prior["input"]==b["input"],"stock state")
    expected=prior["before"]
    ref=b["before"]
    check(expected!=ref and dict(expected,ports=expected["ports"][:2]+ref["ports"][2:3]+expected["ports"][3:])==ref,"only HDMI 3")
    check(status()==BASE and safe_input()==b["input"],"Onn changed")
    text=bundle(False).decode().split('notify("base",preflight())')[0]
    text+=source("core_profile.py").split('def refresh(service):')[1].split('def await_ready(')[0].join(['\ndef refresh(service):','\n'])
    text+=source("input_switch_tv.py").split("def menu_check()")[0].replace('"getAppInfo","launch"','"getAppInfo"')
    text+="\nexpected="+repr(expected)+"\n"+r'''
system_check()
require(audio_absent() and profile_snapshot(ORIGINAL)==expected and foreground()=="com.webos.app.hdmi1","unexpected baseline")
require(read_state()[1]=="NO_AUDIO","HDMI signal already present")
refresh("extinput-integration.service")
time.sleep(6)
print(json.dumps(dict(front=foreground(),profile=profile_snapshot(ORIGINAL),row=read_state())))
'''
    check(all(k not in text for k in ("setConfigs","setSystemSettings",'"launch"','--dts')),"refresh only")
    compile(text,"<refresh>","exec")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=text.encode(),timeout=34))
    r.update(utc=stamp(),input=safe_input(),onn=status())
    r["identical"]=r["profile"]==ref and r["input"]==b["input"]
    print({k:v for k,v in r.items() if k!="profile"})
    with (OUT/"resident-refresh.json").open("x") as f:json.dump(r,f,indent=2)
    check(r["identical"] and r["front"]=="com.webos.app.hdmi1","stock profile changed")
if __name__=="__main__":
    check(sys.argv[3:]==["restore-cache"],"refresh only")
    run(*sys.argv[1:3])
