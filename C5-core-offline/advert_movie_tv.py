"""Compare HDMI 2 and 3 with one HDMI 1 change, no format override."""
import sys
def command(timeout):
    if not select.select([0],[],[],timeout)[0]:return b""
    return sys.stdin.buffer.read(1)

def observe_input(v,at):
    v.setdefault("edid",[]).append([at,edid_digest(1)])
    a=luna_audio("getARCState")
    v.setdefault("link",[]).append([CLOCK(),a.get("arcActivation"),a.get("audioDeviceType"),
        sorted(x["hexSAD"] for x in a.get("advancedEarcCapability",[]))==REF["profile"]["connected"]])

def movie_rounds(r,t0):
    r["rounds"]=[]
    print(json.dumps(["ready",True]),flush=True)
    for i,away in enumerate(SCHEDULE):
        go=command(22 if i==0 else 9)
        if go==b"F":return
        require(go==b"P" and CLOCK()-t0<30000000+57000000*i,"play deadline")
        require(edid_digest(1)==TARGET and audio_absent() and values("hdmi")["AudioData"]=="1","live source")
        v=compare_inputs("MAT",30,away,"per-input",observe_input)
        v["control"]=controls()
        r["rounds"].append(v)
        tail=v["rows"][-5:]
        good=bool(v.get("final")) and not v["errors"] and not v["faults"] and len(tail)==5 and all(
            row[1:6]==["MAT","192000","HDMI_PORT3","1","TRUEHD"] and row[7:11]==["0","On","0","6"]
            for row in tail) and values("hdmi")["AudioData"]=="1" and all(
            digest==TARGET for _,digest in v["edid"]) and v["control"]["ports"][0]==TARGET
        if good:check_other(v["control"])
        again=i+1<len(SCHEDULE) and good
        print(json.dumps(["round",dict(again=again,away=away,last=tail[-1:] or None,events=v["events"],
                                      faults=len(v["faults"]),errors=v["errors"])]),flush=True)
        if not again:
            require(command(12)==b"F","movie stop")
            return
