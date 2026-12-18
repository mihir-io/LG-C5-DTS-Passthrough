"""Read-only C5 HDMI capabilities and service health."""
KEY="tv.model.edidType"
ORIGINAL="TrueHD"
TRIAL="TrueHD+dts"
SERVICES=("arccontroller.service","extinput-integration.service")
def luna_audio(action):
    table={"getConfigs":("config",{"configNames":[KEY]}),
           "getARCEDIDInfo":("arccontroller",{}),"getARCState":("arccontroller",{})}
    return request_audio(action,*table[action])
def request_audio(action,service,data):
    msg=json.dumps(data,separators=(",",":"))
    require("'" not in msg and re.fullmatch("[a-zA-Z]+",service+action),"request")
    cmd="/usr/bin/luna-send -w 3000 -n 1 luna://com.webos.service."+service+"/"+action+" '"+msg+"'"
    p=subprocess.check_output(["/usr/bin/timeout","5","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
                              stdin=subprocess.DEVNULL,stderr=subprocess.STDOUT,timeout=6)
    o=json.loads(p)
    require(o.get("returnValue") is True,action+" declined")
    return o
def profile():
    return luna_audio("getConfigs")["configs"][KEY]
def running_audio():
    return subprocess.check_output(["/bin/systemctl","is-active"]+list(SERVICES),
          stdin=subprocess.DEVNULL,timeout=3).splitlines()==[b"active",b"active"]
STOCK_LINK="29809a6e4e6cc133d5440ee486b4fb1a656d4e5e46347e25dd36581d353bdb1a"
DTS_LINK="dbae8a2490cc580b8c73a89ebee8664ee812e8b108e2dfe766699f328f4c60ae"
BLOCKS={ORIGINAL:"2c0f7f07150750570600675400",TRIAL:"320f7f071507505706003d1ec05f7e07675400"}

def edid_digest(port):
    data=lines("/proc/lg/hdmi20/port%d/edid"%(4-port))
    rows=[re.findall(r"\[0x([0-9a-f]{2})\]",s) for s in data if re.match(r"^\[0x[0-9a-f]{2}\] \| \[0x",s)]
    require(len(rows)>=16 and all(len(row)==17 and int(row[0],16)==i for i,row in enumerate(rows)),"EDID rows")
    b=bytes(int(v,16) for row in rows for v in row[1:])
    n=128*(1+b[126])
    require(b.startswith(bytes.fromhex("00ffffffffffff00")) and n in (256,512) and len(b)>=n
            and all(sum(b[p:p+128])%256==0 for p in range(0,n,128)),"EDID checksum")
    return hashlib.sha256(b[:n]).hexdigest()
def db_digest():
    out={}
    for n in ("configd_db.json","configd_factory_db.json"):
        with open("/var/preferences/"+n,"rb") as fp:b=fp.read(2000000)
        require(0<len(b)<2000000,"db size")
        out[n]=hashlib.sha256(b).hexdigest()
    return out
def arc_template():
    e=luna_audio("getARCEDIDInfo")
    require(e["eARC"] is True and e["arcHDMIPort"]==2 and e["earcSADB"]=="835f0000","eARC")
    rows=sorted(e["edidInfo"],key=lambda v:v["port"])
    require([v["port"] for v in rows]==[1,2,3,4] and all(
        v["dynamicEdid"] and v["SADB"]=="835f0000" for v in rows)
        and rows[0]["SADs"]==e["earcSADs"],"proposal")
    return [v["SADs"] for v in rows]
def receiver():
    a=luna_audio("getARCState")
    require(a["arcActivation"]=="eARC" and a["audioDeviceType"]=="arc","receiver")
    caps=sorted(v["hexSAD"] for v in a["advancedEarcCapability"])
    require("3e1fc0" in caps and "5f5401" in caps,"receiver capability")
    return caps
def profile_snapshot(want):
    require(running_audio() and profile()==want,"profile or service")
    r=dict(config=want,connected=receiver(),db=db_digest(),templates=arc_template(),
           ports=[edid_digest(i) for i in range(1,5)])
    require(r["templates"][0]==BLOCKS[want] and
            r["ports"][0]==(STOCK_LINK if want==ORIGINAL else DTS_LINK),"HDMI 1 not ready")
    return r
def fresh_status():
    system_check()
    require(audio_absent(),"audio driver still present")
    r=profile_snapshot(ORIGINAL)
    r["ram_clear"]=not any(n.startswith("c5-core-") for n in os.listdir("/tmp"))
    r["audio_absent"]=audio_absent()
    r["pcm"]=preview()["samples"]
    r["taint"]=int(raw("/proc/sys/kernel/tainted"))
    r["audio_events"]=audio_events()
    return r
def audio_events(resident=None):
    buf=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2).decode("ascii","replace")
    if resident is not None:
        resident["driver_log_checks"]+=1
        if resident_faults(buf):
            resident["fault"]=CLOCK()
            raise ValueError("driver or kernel health event")
    return [s[-210:] for s in buf.splitlines() if
        re.search(r"_cb_output_status|hd status codec=|earc_route: unloaded|codec 48 \(DTS\)|audio_hal_earc_set_audio_mode|audio_hal_earc_set_output_format",s)
        or (globals().get("VLC_MA",False) and re.search(r"earc_route: (?:hd name codec=|HDMI type |pass match index=)|alsa_decoder_codec index 1 codec 51 ",s))][-60:]
def trial_db(base):
    # The main and factory snapshots both contain the same model field.
    # Compare the exact raw images whenever possible. Allow only the same
    # complete JSON object if configd reorders or escapes a value.
    out={}
    for n,sha in base.items():
        with open("/var/preferences/"+n,"rb") as fp:b=fp.read(2000000)
        field=b'"edidType": "TrueHD"'
        require(b.count(field)==1 and hashlib.sha256(b).hexdigest()==sha and
                json.loads(b)["tv.model"]["edidType"]==ORIGINAL,"configd baseline")
        out[n]=b.replace(field,b'"edidType": "TrueHD+dts"')
    return out
def db_comparison(base,expected,current):
    state={}
    for n,b in expected.items():
        with open("/var/preferences/"+n,"rb") as fp:data=fp.read(2000000)
        require(hashlib.sha256(data).hexdigest()==current[n],"database moved")
        if data==b:state[n]="expected bytes"
        elif current[n]==base[n]:state[n]="unchanged"
        elif json.dumps(json.loads(data),sort_keys=True)==json.dumps(json.loads(b),sort_keys=True):
            state[n]="same JSON"
        else:
            x,y=json.loads(b),json.loads(data)
            state[n]="different: "+",".join(sorted(k for k in set(x)|set(y) if x.get(k)!=y.get(k)))[:100]
    return state
def info():
    return profile_snapshot(ORIGINAL)
