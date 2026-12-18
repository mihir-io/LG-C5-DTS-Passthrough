"""Replay the C5's stock Optical test with a bounded optical permission."""
import json
from pathlib import Path
import optical_guard
def require(ok,why):
    if not ok:raise ValueError(why)
def run():
    optical_guard.require=require
    here=Path(__file__).resolve().parent
    saved=here/"sound-recovery-live.json"
    record=json.loads(saved.read_text())["truehd-optical"] if saved.exists() else json.loads(
        (here/"build/cue/switch-truehd-optical-01.json").read_text())
    r=record["tv"]
    t=next(v[0] for v in r["events"] if v[1]=="request")
    back=next(v[0] for v in r["events"] if v[1]=="return")
    data={"armed":t-3500000}
    def observe(d,row,x,output):
        return optical_guard.output_guard(d,row,x,lambda:{"soundOutput":output})
    for row in r["rows"]:
        x=row[0]
        if x<data["armed"]:continue
        observe(data,row,x,"external_optical" if t<=x<back else "external_arc")
    require(data.get("done") and data["left"]<back<data["done"],"TV reconnect")
    invalid=next(s for s in r["rows"] if s[8:10]==["Off","1"])
    def denied(d,s,at,out):
        try:observe(d,s,at,out)
        except ValueError:return
        raise ValueError("unexpected acceptance")
    for state,when,out in [({},t,"external_optical"),(data,t,"external_optical"),
          ({"armed":t},t+11000000,"external_optical"),({"armed":t},t+1,"external_arc"),
          ({"armed":t,"left":t},t+17000000,"external_arc"),
          ({"armed":t,"left":t},t+9000000,"external_optical"),
          ({"armed":t},t+50,"tv_speaker")]:
        denied(state,invalid,when,out)
    for key,val in [(1,"DTS_HD"),(3,"HDMI_PORT2"),(9,"0")]:
        q=invalid.copy()
        q[key]=val
        denied({"armed":t},q,t+500,"external_optical")
    print("Stock optical trace passed, 10 invalid cases declined")
if __name__=="__main__":run()
