"""The two eARC re-enable stops are evidence of a race, never passing streams."""
from verify_reopen import *
def rejected(n,tag):
    r=cleanup(n,fast,("optical activity budget",))
    c=r["core"]
    w=c["optical_counters"][-1]
    t=get("fed-fast-"+tag)["tv"]
    d=t["signal"][0][2]+1
    check(t["errors"]==["controller stopped"] and not t["guard"] and not t["menu_owner"] and
          next(v for u,k,v in t["events"] if k=="settled")==t["options_before"]
          and w["changes"][0][1][-1]==d and w["changes"][-1][1][-1]==d+1,"admission gap")
    b=next(u for u,k,v in t["events"] if k=="return_reply")
    accepted=w["changes"][-1][0]
    on=next(z[0] for z in c["samples"] if z[0]>w["start"] and z[8]=="On")
    check(on>accepted>b and any(z[0]<accepted and z[0]>b and z[1:3]==["DTS_HD","192000"] and z[8]=="Off"
          for z in c["samples"]),"premature acceptance")
    return dict(session=n,admission=round((accepted-b)/1e6,3),first_on=round((on-b)/1e6,3))
def quick():
    r=cleanup(24,fast,("optical activity budget",))
    starts=[return_stats("fast-"+tag,delay,r) for tag,delay in (("ma2",2000),("core2",2000),("ma05b",500),("core05",500))]
    missing=get("fed-fast-ma05")
    check(missing["fed"]["stderr"].endswith("ValueError: endpoint\n") and
          sum(k=="ready" for k,v in missing["fed"]["events"])==1,"no second ALSA stream")
    nhk(missing["nhk"])
    return dict(success=starts,stops=[rejected(24,"earcma"),rejected(25,"earcma2")])
if __name__=="__main__":print(json.dumps(quick()))
