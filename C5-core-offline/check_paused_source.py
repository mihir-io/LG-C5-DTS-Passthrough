"""Test the explicit paused response from recorded C5 and Onn observations."""
from pathlib import Path
import json
import optical_guard as g
import vlc_repeat_tv as supervisor
from check_optical import require

def test():
    here=Path(__file__).resolve().parent
    pair=here/"sound-recovery-live.json"
    if pair.exists():
        saved=json.loads(pair.read_text())
        r=saved["first_auto_session"]
        inputs=saved["first_auto"]
    else:
        r=json.loads((here/"build/cue/dts-ma-06.json").read_text())
        inputs=json.loads((here/"build/cue/switch-dtshd-auto-06.json").read_text())
    supervisor.require=require
    g.foreground=lambda:"com.webos.app.hdmi1"
    g.DTS_LINK="expected"
    g.sound_items=lambda:inputs["tv"]["after"]
    g.edid_digest=lambda i:g.DTS_LINK
    source=inputs["onn"]
    require(any(all(x["state"]=="PAUSED" and not x["active"] and not x["outputs"]
                and x["hdmi"]=="trial" for x in source[i:i+3]) for i in range(len(source)-2)),"pause evidence")
    st={"transitions":[]}
    for s in r["core"]["samples"]:
        supervisor.switch_sample(st,s,s[0])
        if st.get("gap") and s[0]-st["gap"]>11000000:break
    for i,value in [(1,"DTS_HD"),(3,"UNKNOWN"),(3,"HDMI_PORT2"),(4,"1"),(8,"Off"),(9,"1")]:
        t=s.copy()
        t[i]=value
        require(not g.confirm_paused_source(st,t,t[0]),"wrong state accepted")
    g.edid_digest=lambda i:"different"
    require(not g.confirm_paused_source(st,s,s[0]),"wrong HDMI profile")
    g.edid_digest=lambda i:g.DTS_LINK
    require(not g.confirm_paused_source(st,s,st["gap"]+20000000),"expired")
    require(g.confirm_paused_source(st,s,s[0]),"idle TV")
    require("gap" not in st and not st["compressed"],"pause did not settle")
    print("Confirmed idle on the recorded dropout. Eight invalid cases rejected.")
if __name__=="__main__":test()
