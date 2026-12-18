"""A short sink-presence pulse during eARC re-enable can be produced by the C5 itself."""
from option_resident import phased, once, owner, check, sys

HOLD = '''
def earc_hold(st,data,gap,current,power,row,now):
    if gap["mode"]!="earc":return False
    # A single short loss was measured during eARC re-enable with stock PCM.
    # No EDID, app, or menu command is authorized by a missing signal.
    if current!=NORMAL:
        require("return_at" not in gap,"repeated eARC change")
        return False
    gap.setdefault("return_at",now)
    if row[8]=="Off":gap["earc_off"]=True
    if not power[1]:
        require(gap.get("reduced") in OPTION_EDID["earc"] and not gap.get("restored_pin")
                and now-gap["return_at"]<3200000 and not gap.get("sent"),"unexpected eARC loss")
        if "pulse" not in gap:
            gap["pulse"]=now
            sleep_note(st,data,"earc signal low",power)
        require(now-gap["pulse"]<2100000,"eARC signal did not return")
        gap.pop("stable",None)
        return True
    if "pulse" in gap and not gap.get("restored_pin"):
        require(now-gap["pulse"]<2100000,"late eARC signal")
        gap["restored_pin"]=now
        sleep_note(st,data,"earc signal high",power)
    if (not gap.get("earc_off") or not gap.get("reduced") or edid_digest(3)!=FED_TRIAL):
        gap.pop("stable",None)
        return True
    return False
'''

def handshake():
    base,ref=phased()
    b=once(base.decode("ascii"),"def options_idle(",HOLD+"\ndef options_idle(")
    b=once(b,'''    require(foreground()==HDMI_THREE and power[1] and (current==NORMAL or KNOWN.get(current)==gap["mode"]),
            "unrelated input, menu or receiver change")''',
            '''    require(foreground()==HDMI_THREE and (current==NORMAL or KNOWN.get(current)==gap["mode"]),
            "unrelated input or menu change")
    if earc_hold(st,data,gap,current,power,row,now):return True
    require(power[1],"unexpected sink loss")''')
    # Even if the block changes during the subsequent checks, no eARC-specific write.
    b=once(b,'        update_return(st,data,gap)\n        return False',
             '''        require(gap["mode"]!="earc","eARC transition requires LG readback")
        update_return(st,data,gap)
        return False''')
    check(all(b.count(x)==base.count(x.encode()) for x in
              ("setSystemSettings","setConfigs","service_update(","updateEdid",'"launch"')),"scope")
    compile(b,"<eARC presence>","exec")
    return b.encode("ascii"),ref

if __name__=="__main__":owner(*sys.argv[1:],prepare=handshake)
