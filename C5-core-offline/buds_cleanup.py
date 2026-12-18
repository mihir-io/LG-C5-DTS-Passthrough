"""Forget only the test pairing after the C5 is back on stock HDMI 1 and eARC."""
from buds_manage import pinned,base,get,check,sys,ssh,OUT,json,subprocess,re,stamp
FINISH=r'''
system_check()
def stock_and_idle():
    require(audio_absent() and foreground()=="com.webos.app.hdmi1" and sound_items()==PRIOR
            and read_state()[8:10]==["On","0"] and profile_snapshot(ORIGINAL)==SAVED,"stock first")
def forget(addr):
    stock_and_idle()
    require(buds_target()==(addr,"disconnected"),"Buds still active")
    payload=shlex.quote(json.dumps({"address":addr},separators=(",",":")))
    cmd="/usr/bin/luna-send -w 4000 -n 1 luna://"+SRC+"/removePairedDevice "+payload
    p=subprocess.run(["/usr/bin/timeout","6","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=7)
    return json.loads(p.stdout).get("returnValue")
stock_and_idle()
addr,state=buds_target()
x={"before":[state,buds_status(addr)]}
for i in range(34):
    if state=="disconnected":break
    time.sleep(1)
    state=buds_target()[1]
require(state=="disconnected" and not buds_status(addr)["source"],"still connected")
x["removed"]=forget(addr)
for _ in range(15):
    time.sleep(.55)
    devices=bt_read(SRC,"getPairedDevices")
    radio=bt_read(BT,"device/getStatus")
    require(devices.get("returnValue") and radio.get("returnValue"),"Bluetooth readback")
    x.update(count=devices["count"],paired=any((matches(v) or v["address"].lower()==addr.lower()) and v.get("paired")
                  for v in radio["devices"]),remote=any(v.get("paired") and v.get("name","").startswith("LGE MR") for v in radio["devices"]))
    if x["count"]==0 and not x["paired"]:break
x.update(menu=sound_items(),row=read_state(),output=bt_read("com.webos.service.audio","getSoundOutput"))
print(json.dumps(x))
'''
def run(pipe,pin,tag):
    check(re.fullmatch("finish[0-9]+",tag),"cleanup")
    code=base()+pinned()+"\nSAVED="+repr(get("buds-pre")["profile"])+"\n"+FINISH
    check(code.count("/removePairedDevice")==1 and all(v not in code for v in ("setSystemSettings","setConfigs","/connect ","/disconnect ")),"scope")
    compile(code,"<headphone cleanup>","exec")
    x=json.loads(subprocess.check_output(ssh(pipe,pin),input=code.encode("ascii"),timeout=64))
    x["utc"]=stamp()
    with (OUT/("buds-"+tag+".json")).open("x") as f:json.dump(x,f,indent=2)
    print(x)
    check(x["count"]==0 and not x["paired"] and x["remote"],"Bluetooth state")
if __name__=="__main__":run(*sys.argv[1:])
