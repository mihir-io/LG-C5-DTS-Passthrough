"""Control the temporary Buds pairing separately from any DTS session."""
from fedora_probe import base,get,check,OUT,ssh,source,json,stamp,sys,subprocess,re
from buds_read import BT_READ
def pinned():
    data=get("buds-read-pair2")
    check(get("buds-read-source")["getPairedDevices"]["count"]==0 and data["bud"]["address_matches"]
          and data["bud"]["kind"]=="bt_audio" and data["a2dp"]["playing"] and re.fullmatch("[a-f0-9]{64}",data["id"]),"pairing evidence")
    menu=get("buds-pre")["menu"]
    check(menu["soundOutput"]=="external_arc" and menu["prevSoundOutput"]=="tv_external_speaker","reference route")
    return "\nBUD_ID="+repr(data["id"])+"\nPRIOR="+repr(menu)+"\n"+BT_READ.split("def bt_masks(")[0]+source("buds_link_tv.py")
BACK=r'''
system_check()
require(audio_absent() and foreground()=="com.webos.app.hdmi1","expected stock on HDMI 1")
r=dict(menu=sound_items(),front=foreground(),row=read_state(),events=[])
def note(k,v):
    r["events"].append([CLOCK(),k,v])
a,state=buds_target()
r["before"]=[state,buds_status(a)]
restore_route(note)
for _ in range(18):
    row=read_state()
    if row[8:10]==["On","0"]:break
    time.sleep(.48)
r.update(after=[buds_target()[1],buds_status(a)],result=sound_items(),end=row)
print(json.dumps(r))
'''
def run(pipe,pin,tag):
    check(re.fullmatch("back[0-9]+",tag),"route")
    body=base()+pinned()+"\nTARGET=('soundOutput','external_arc','bt_soundbar')\n"
    body+="\ndef option_set("+source("option_trip_tv.py").split("def option_set(")[1].split("def option_child(")[0]
    body+=BACK
    check(body.count("setSystemSettings")==1 and not any(k in body for k in ("updateEdid","removePairedDevice","setConfigs")),"scope")
    compile(body,"<stock ARC>","exec")
    data=json.loads(subprocess.check_output(ssh(pipe,pin),input=body.encode("ascii"),timeout=38))
    data["utc"]=stamp()
    with (OUT/("buds-"+tag+".json")).open("x") as f:json.dump(data,f,indent=2)
    print(data)
if __name__=="__main__":run(*sys.argv[1:])
