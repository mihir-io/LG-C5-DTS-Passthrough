"""Short test of a single, uninterrupted Fedora DTS source through an input change."""
import hashlib
if "arc_signal" not in globals():
    from arc_guard import arc_event,arc_path_check,arc_signal,arc_link,arc_window,require_arc


def published_route(s,port,owner,auto,db):
    """Verify the same dynamic profile after LG publishes HDMI 1 as well."""
    arc_link(s,port,owner,regenerated=True)
    require_arc(s["db"]==db and s["end"]-s["begin"]<4000000 and
                all(s[key]==auto[key] for key in ("services","state","cache","menu","info")),
                "changed settings during switch")
    expected=list(auto["links"])
    expected[0]=auto["hdmi1"]
    rows=[dict(x) for x in auto["controls"]["data"]]
    require_arc([x["inputPort"] for x in rows]==[3,2,1],"input controls")
    rows[2]["sads"]=auto["info"]["earcSADs"]
    require_arc(s["controls"]==dict(auto["controls"],data=rows) and
                [hashlib.sha256(bytes.fromhex(p)).hexdigest() for p in s["ports"]]==expected,
                "unrelated HDMI capability change")
    return expected[port-1]


def watch_switch(r,owner,db):
    deadline=r["driver"]["window"]+28100000
    def beat():
        progress("running")
        require(not select.select([0],[],[],0)[0],"control ended")
        c=check_active(False)
        require(c["input_starts"]<=2 and c["hd_status_accepts"]<=2,"extra route activation")
        r.setdefault("beats",[]).append([CLOCK(),c])
        for line in audio_events():
            if line not in r["log"]:
                r["log"].append(line)
        return c

    def sample(port,seconds,frames,settling=False):
        end=CLOCK()+int(seconds*1e6)
        require(end+650000 < deadline,"insufficient driver time")
        last=0
        while CLOCK()<end:
            f=arc_frame(port)
            if globals().get("LIMIT_TEST"):
                f["input1"]=edid_digest(1)
            frames.append(f)
            require(f["owner"]==owner and f["arc_on"]=="1" and
                    f["hdmi"][2] in ("DTS","PCM","NO_AUDIO") and edid_digest(3)==TARGET,
                    "route or source changed")
            if not settling:
                arc_path_check(f["outputs"])
            else:
                require(f["outputs"][1][:3]==["0","0","0"] and f["outputs"][3][0]=="Off",
                        "unexpected secondary output")
            if CLOCK()-last>450000:
                beat()
                last=CLOCK()
            require(not select.select([0],[],[],.135)[0],"source interrupted")

    def switch_to(port,label):
        beat()
        step=r[label]=dict(request=CLOCK(),transition=[],frames=[])
        require(lg_app("launch",port)["ok"],"input request rejected")
        step["reply"]=CLOCK()
        # HDMI 1 can lose its clock for several seconds when LG publishes
        # its new EDID there. Give the Onn time to establish live PCM.
        sample(port,3.55 if port==1 else 1.70,step["transition"],True)
        require(foreground()=="com.webos.app.hdmi"+str(port),"input not selected")
        if port==1 and globals().get("LIMIT_TEST"):
            progress("read1")
        sample(port,1.55 if port==1 else (2.55 if globals().get("LIMIT_TEST") else 3.0),step["frames"])
        beat()
        step["last"]=arc_snapshot()
        step["stats"]=beat()
        step["read_at"]=CLOCK()
        target=published_route(step["last"],port,owner,AUTO,db)
        # Require actual audio data on each leg before counting it as a return.
        codec="PCM" if port==1 else "DTS"
        slot=arc_signal(step["last"]["sample"],port,codec,owner,target)
        arc_event(r["log"],step["request"],step["last"]["end"],codec,slot)

    sample(3,3.85 if globals().get("LIMIT_TEST") else 4.35,r["frames"])
    beat()
    r["last"]=checked_snapshot(3,owner,AUTO["links"],TRIAL,db)
    r["stats"]=beat()
    r["read_at"]=CLOCK()
    slot=arc_window(r["frames"],3,"DTS",owner,TARGET)
    arc_event(r["log"],r["regenerated"]["end"],r["last"]["end"],"DTS",slot)
    require(r["stats"]["input_starts"]==r["stats"]["hd_status_accepts"]==1,
            "first stream not established")
    switch_to(1,"away")
    switch_to(3,"back")
    require(CLOCK()<deadline,"switch deadline")
