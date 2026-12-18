"""Replay the observed stock TrueHD gap and two interrupted DTS-HD runs."""
import json
from pathlib import Path
import vlc_repeat_tv as supervisor

def require(ok,msg):
    if not ok:raise ValueError(msg)

def check_guard():
    supervisor.require=require
    root=Path(__file__).resolve().parent
    saved=root/"input-switch-live.json"
    tv=(json.loads(saved.read_text())["truehd"] if saved.exists() else
        json.loads((root/"build"/"cue"/"switch-truehd-01.json").read_text()))["tv"]
    prior=json.loads((root/"vlc-ma-live.json").read_text())
    def run(rows):
        state={"transitions":[]}
        for row in rows:supervisor.switch_sample(state,row,row[0])
        return state
    def fail(rows,reason):
        try:run(rows)
        except ValueError as e:
            if str(e)==reason:return
            raise
        raise ValueError("unexpected acceptance of "+reason)
    mat=run(tv["rows"])
    require([v[1] for v in mat["transitions"]]==["suspended","resumed"]
            and mat["transitions"][-1][3]=="MAT" and "gap" not in mat,"stock transition")
    hd=prior["first"]["trial"]["core"]["samples"][-7:]
    require("gap" in run(hd),"original input switch")
    a=hd[0].copy()
    a[0]=hd[-1][0]+3200000
    returned=run(hd+[a])
    require("gap" not in returned and returned["transitions"][-1][3]=="DTS_HD","HD return")
    bad=hd[-1].copy()
    bad[4]="1"
    fail(hd+[bad],"source changed")
    bad=hd[-1].copy()
    bad[1]="DTS_HD"
    fail(hd+[bad],"source changed")
    bad=hd[-1].copy()
    bad[0]+=21000000
    fail(hd+[bad],"source return timed out")
    fail(prior["optical"]["trial"]["core"]["samples"][-5:],"eARC or output mute changed")
    for selected in (["On","1"],["Off","0"]):
        bad=a.copy()
        bad[8:10]=selected
        fail(hd+[bad],"eARC or output mute changed")
    print("TrueHD",mat["transitions"],"Previous switch plus simulated return",returned["transitions"])
    print("Foreign active source, invalid port signal, timeout, optical, mute and eARC loss declined")
if __name__=="__main__":check_guard()
