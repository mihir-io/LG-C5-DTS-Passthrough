"""Find the installed TV settings UI calls for Bluetooth audio output. Read-only."""
from advert_read import base,ssh,sys,json,subprocess,re,check,OUT
UI=r'''
system_check()
root="/usr/palm/applications/com.palm.app.settings"
paths=[]
for path,dirs,files in os.walk(root):
    dirs[:]=[d for d in dirs if d not in ("resources","node_modules","locale","fonts","images")]
    for name in files:
        if not name.endswith((".js",".qml",".jsbin",".pak",".qmlc",".rcc",".html","appinfo.json")):continue
        p=os.path.join(path,name)
        size=os.stat(p).st_size
        paths.append((p[len(root):],size))
print(json.dumps([paths[:40],sorted(paths,key=lambda p:-p[1])[:10],os.listdir(root)[:38]]))
'''
def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"label")
    code=base()+UI
    if tag.startswith("methods"):
        code=base()+r'''
system_check()
with open("/usr/palm/applications/com.palm.app.settings/main.js","r",encoding="utf8") as f:txt=f.read(3400000)
hits=[]
for match in re.finditer(r"btaudiosrc|removePairedDevice|getPairedDevices|startDiscovery|notifyUserSelection|onDeviceSelectionMenu",txt,re.I):
    i=match.start()
    if len(hits)>80:break
    hits.append([i,txt[i-108:i+177]])
print(json.dumps(hits))
'''
    if tag.startswith("sound"):
        code=base()+r'''
system_check()
with open("/usr/palm/applications/com.palm.app.settings/main.js","r",encoding="utf8") as f:txt=f.read(3400000)
hits=[]
for match in re.finditer(r"bt_audio|pairedBluetoothDevices|bluetoothDeviceAddress|connectBluetooth|bluetoothAddress|bluetoothDeviceList",txt,re.I):
    i=match.start()
    chunk=txt[i-147:i+184]
    if re.search(r"address|connect|deviceList|bluetoothDeviceAddress",chunk,re.I) and (not hits or i-hits[-1][0]>144):
        hits.append([i,chunk])
print(json.dumps(hits[:80]))
'''
    if tag.startswith("action"):
        code=base()+r'''
system_check()
with open("/usr/palm/applications/com.palm.app.settings/main.js","r",encoding="utf8") as f:txt=f.read(3400000)
hits=[]
for match in re.finditer(r"connect|remove|delete|address|bt_audio",txt[1738100:1757000],re.I):
    i=match.start()+1738100
    if not hits or i-hits[-1][0]>180:hits.append([i,txt[i-90:i+174]])
print(json.dumps(hits))
'''
    check(not any(k in code for k in ("setSystemSettings","setConfigs","luna://com.webos.service.btaudio")),"read")
    x=json.loads(subprocess.check_output(ssh(pipe,pin),input=code.encode("ascii"),timeout=21))
    with (OUT/("buds-ui-"+tag+".json")).open("x") as f:json.dump(x,f,indent=2)
    for v in x:print(v)
if __name__=="__main__":run(*sys.argv[1:])
