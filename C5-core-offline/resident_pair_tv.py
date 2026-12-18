"""Observe one live resident driver, returning HDMI 1 before ending either switch."""
import sys,select
def device_active():
    system_check()
    x=controls()
    require(not x["absent"] and x["front"]==HOME and x["ports"][0]==DTS_LINK,"changed EDID or route")
    require(all(x[k]==REF[k] for k in ("services","cache","menu")) and
            all(x[k]==REF["profile"][k] for k in ("config","connected","db","templates")) and
            x["ports"][1:]==REF["profile"]["ports"][1:],"changed services or profile")
    dynamic_target(x["edid"])
    require(statnum("mode")==7 and statnum("selftest_passed")==1 and statnum("gate_open")==1,"driver not ready")
    x["inode"]=os.stat(MODULE).st_ino
    return x

def monitor_link(v,ts):
    observe_input(v,ts)
    v.setdefault("stats",[]).append([ts,statnum("input_starts"),statnum("calls_matched"),statnum("hd_status_accepts")])
    require(v["link"][-1][1:]==["eARC","arc",True] and v["edid"][-1][1]==DTS_LINK and
            v["monitor"][-1][1]==INSTANCE,"HDMI capabilities or ownership")

def do_rounds():
    global INSTANCE
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    signal.signal(signal.SIGPIPE,signal.SIG_IGN)
    first=device_active()
    INSTANCE=first["inode"]
    print(json.dumps(["start",first]),flush=True)
    for destination in SCHEDULE:
        if not select.select([0],[],[],38)[0] or sys.stdin.buffer.read(1)!=b"P":break
        require(device_active()["inode"]==INSTANCE,"different driver before switch")
        t=compare_inputs(CODEC,30,destination,"resident-eim",monitor_link)
        t["destination"]=destination
        try:
            t["control"]=device_active()
            require(t["control"]["inode"]==INSTANCE,"different driver on return")
        except Exception as e:t["errors"].append(str(e)[:100])
        print(json.dumps(["round",t],separators=(",",":")),flush=True)
        if t["errors"] or t["faults"] or not t.get("final"):break
    print(json.dumps(["finished",True]),flush=True)
