"""Use only the one audio device identified when the user paired the headphones."""
SRC="com.webos.service.btaudiosrc"
def buds_target():
    r=bt_read(SRC,"getPairedDevices")
    require(r.get("returnValue") and r.get("count")==1 and len(r["devices"])==1,"expected one paired audio sink")
    x=r["devices"][0]
    addr=x["address"]
    require(re.fullmatch("([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}",addr) and x["type"]=="bt_audio"
            and hashlib.sha256(addr.lower().encode("ascii")).hexdigest()==BUD_ID,"headphones changed")
    return addr,x["state"]
def buds_status(addr):
    a=bt_read(BT,"a2dp/getStatus",dict(address=addr))
    s=bt_read(SRC,"getConnectedDevice")
    return dict(a2dp=a.get("connected"),playing=a.get("playing"),pending=a.get("connecting"),
                source=s.get("connected"),kind=s.get("type"),valid=bool(a.get("returnValue") and
                a.get("address","").lower()==addr.lower() and s.get("returnValue")))
def buds_active(x):
    return x["valid"] and x["a2dp"] and x["source"] and x["kind"]=="bt_audio" and not x["pending"]
def restore_route(note):
    for _ in range(3):
        try:
            menu=sound_items()
            if menu["soundOutput"]=="external_arc":break
            require(menu["soundOutput"] in ("bt_soundbar","bt_audio","tv_speaker"),"unrelated route")
            note("return","external_arc")
            note("return_reply",option_set("soundOutput","external_arc"))
        except Exception as e:note("retry",str(e)[:64])
        time.sleep(.8)
    time.sleep(.9)
    m=sound_items()
    require(m["soundOutput"]=="external_arc","eARC not selected")
    if m["prevSoundOutput"]!="tv_external_speaker":
        require(m["prevSoundOutput"] in ("external_arc","bt_soundbar","bt_audio","tv_speaker"),"unrelated history")
        note("history",option_set("prevSoundOutput","tv_external_speaker"))
        time.sleep(.5)
    require(sound_items()==PRIOR,"original sound settings")
