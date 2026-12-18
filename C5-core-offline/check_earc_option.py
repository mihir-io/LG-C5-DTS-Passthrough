"""Replay LG's eARC return signal. No connections or hardware writes."""
from earc_option import handshake
from fedora_probe import get,check,TRIAL,STOCK
from option_resident import PROFILES
from check_options import simulate

def test():
    b=handshake()[0].decode("ascii")
    t=get("fed-opt-arc00")["tv"]
    at=next(ts for ts,k,v in t["events"] if k=="return_reply")
    initial=("external_arc","passThrough","on","bitstream")
    low=next(ts for ts,p in t["levels"] if p[1]==0)
    high=next(ts for ts,p in t["levels"] if ts>low and p[1])
    check(t["sink_loss"][0][1:]==[t["front"],t["options_before"]] and at<low<high<at+2100000,
          "unexpected baseline")
    events=[]
    g=dict(NORMAL=initial,OPTION_EDID=PROFILES,FED_TRIAL=TRIAL,require=check,
           sleep_note=lambda st,d,k,p:events.append(k),edid_digest=lambda p:TRIAL)
    exec(b[b.index("def earc_hold("):b.index("def options_idle(")],g)
    job=dict(mode="earc",reduced=PROFILES["earc"][0])
    def call(now,power,row,job):
        return g["earc_hold"]({}, {},job,initial,power,row,now)
    for ts,power in t["levels"]:
        if ts<at:continue
        row=next(r for r in reversed(t["rows"]) if r[0]<=ts)
        wait=call(ts,power,row,job)
        if not power[1] or not job.get("earc_off"):check(wait,"early action")
    check(events==["earc signal low","earc signal high"] and not wait,"missed recovery")
    g["edid_digest"]=lambda p:STOCK
    check(call(high+1000000,(1,1),row,job),"unverified EDID")
    for now,update in ((high+1000000,{}),(low,{"reduced":None,"restored_pin":None}),
                       (low+2300000,{"restored_pin":None}),(high+4500000,{"restored_pin":None})):
        try:call(now,(0,0),row,dict(job,**update))
        except ValueError:continue
        raise ValueError("accepted repeat, unexpected or long outage")
    for case in ("restored","interrupted","unstable","acceptance"):
        simulate(b,"earc","arc00",case)
    print("Stock eARC pulse, guard limits and read-only recovery passed",round((high-low)/1e6,3))
if __name__=="__main__":test()
