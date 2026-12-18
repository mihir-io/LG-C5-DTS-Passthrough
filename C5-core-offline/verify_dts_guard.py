"""Verify the retained C5 evidence with the Python standard library only."""
from pathlib import Path
from hashlib import sha256
from collections import Counter
import json

ROOT=Path(__file__).resolve().parent

def verify(data):
    def check(value,note):
        if not value:raise ValueError(note)
    for name,digest in data["sha256_lf"].items():
        check(sha256((ROOT/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()==digest,name)
    q=data["target"]
    check(q["stock_dts_gate"]==[["mov","w0, #0"],["ret",""]] and
          q["prior_live_rejections"]==2 and len(q["direct_exports"])==9 and
          q["export_count"]==10991 and not any(q["direct_exports"].values()),"firmware")
    check(data["guard_table_bound_entries"]==0 and
          data["result"]=="No live binding. No source permit. No playback.","activation")
    a=data["live"]
    check(a["decoder_property"]=="decoder-uid=<unknown_type>" and a["control_count"]==840 and
          a["mixer"]["92"]==[2,1,2,0,0] and a["mixer"]["91"]==[1],"audio diagnostics")
    for k in ("first","second"):
        s=a[k]
        check(s["mixer"]==a["mixer"]["81"] and s["graph"]==a["first"]["graph"] and
              s["controller_mute"]==s["arc_cache"]==s["mixer"][5]==0 and
              s["pcm"]==a["mixer"]["92"] and s["underflow"]==19,"changed route")
    rows=data["replay"]["cases"]
    expected={"event","early","loss","loss-before-admission","late","late-final","unbound",
              "fallback","reverse","peer-expiry","bin","mismatch",*{"partial-"+str(i) for i in range(7)}}
    counts=Counter()
    for slot in (0,1):
        slotrows=[v for v in rows if v["slot"]==slot]
        check(len(slotrows)==len(expected) and {v["case"] for v in slotrows}==expected,"coverage")
        for row in slotrows:
            c,e,ops=row["case"],row["events"],row["actions"]
            check(all(r[3]==0 for r in e[:-1]),"premature result")
            if c=="unbound":
                check(e==[[0,"no binding","RESTORE",0]] and not ops,c)
                counts["declined"]+=1
                continue
            check(e[0]==[1,"valid","HOLD_MUTED",0] and len([v for v in e if v[0]==2])==1,
                  "recovery count "+c)
            check(ops[:5]==["hold-hal","mixer-mute","gain-in","gain-out","seal"],"ordering")
            if c in ("late","loss-before-admission"):
                check(len(ops)==5 and len(e)==3,"pre-admission")
            else:
                check(e[1][2]=="ACCEPT_CORE" and e[2][2]=="REQUEST_BYPASS" and
                      e[-2]==[0,"finished","STOCK",0] and e[-3][2]=="RESTORE" and
                      ops[-3:]==["route","stop","mode"],"adapter "+c)
                check(sum(r[2]=="PREPARE_DSP" for r in e)==1,"one DSP preparation")
                if not c.startswith("partial-"):
                    check(ops[5:-3]==["drop","halt","codec","data"],"DSP stop")
            if c=="late-final":
                check(e[-1]==[4,"terminal","STOCK",0],"late proof accepted")
                counts["expired"]+=1
            else:
                check(e[-1]==[3,"finished","STOCK",int(c in ("early","event"))],c)
                counts["checked stop"]+=1
    check(len(rows)==38 and counts=={"declined":2,"expired":2,"checked stop":34},"summary")
    return dict(counts)

if __name__=="__main__":
    print("Saved C5 driver replay",verify(json.loads((ROOT/"dts-guard-results.json").read_text())))
    print("Device checks were read-only. No live DTS playback.")
