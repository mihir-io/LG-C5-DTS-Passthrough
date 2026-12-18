"""Apply only after LG has emitted its own regular ARC proposal, before starting Fedora."""
def links_of(s):
    return [hashlib.sha256(bytes.fromhex(p)).hexdigest() for p in s["ports"]]


def apply_limits(r,owner,db):
    time.sleep(1.65 if PRIME_INPUTS else 3.0)
    pre=r["before_limits"]=arc_snapshot()
    arc_link(pre,3,owner,regenerated=True)
    require(pre["db"]==db and pre["model"]==TRIAL and links_of(pre)==UNRESTRICTED["links"]
            and all(pre[k]==UNRESTRICTED[k] for k in ("cache","services","state","menu","info","controls")),
            "unrecognized input proposal")
    check_active(True)
    front="com.webos.app.hdmi3"
    previous=UNRESTRICTED["links"]
    if PRIME_INPUTS:
        # LG writes the previously inactive port's pending capabilities on
        # its first selection. Do this while no test source is open.
        require(lg_app("launch",1)["ok"],"HDMI 1 preparation")
        time.sleep(1.35)
        front="com.webos.app.hdmi1"
        previous=WIDE_LINKS
        p=r["published"]=arc_snapshot()
        arc_link(p,1,owner,regenerated=True)
        require(p["db"]==db and links_of(p)==previous and all(
                p[k]==AUTO[k] for k in ("state","services","cache","menu","controls","info")),
                "unexpected HDMI 1 proposal")
        check_active(True)
    r["applied"]=[]
    for p in (3,1):
        require(arc_owner()==owner and foreground()==front and
                db_digest()==db and profile()==TRIAL,"unexpected profile owner")
        restrict_source(p,previous[p-1])
        r["applied"].append([p,CLOCK()])
    if PRIME_INPUTS:
        require(lg_app("launch",3)["ok"],"return to the restricted source")
    time.sleep(2.85 if PRIME_INPUTS else 2.65)
    require(edid_digest(3)==TARGET and edid_digest(1)==CORE_LINKS[0],"limit changed")


def finish_limits(r):
    # Called by the independent cleanup process after driver and model removal.
    # Give the stock service one input cycle to clear its own published records.
    current=[edid_digest(p) for p in (1,2,3,4)]
    require(all(cur in (LINKS[i],WIDE_LINKS[i],CORE_LINKS[i]) for i,cur in enumerate(current)),
            "unowned HDMI profile on cleanup")
    if current!=LINKS or luna_audio("getARCEDIDInfo").get("earcSADs")!=NORMAL_AUDIO:
        if foreground()=="com.webos.app.hdmi3":
            arc_back()
        require(foreground()=="com.webos.app.hdmi1" and
                identity_services()==BASELINE["services"] and
                luna_audio("getARCState").get("arcActivation")=="ARC","unexpected topology on cleanup")
        r["cycle"]=True
        try:
            require(lg_app("launch",3)["ok"],"stock HDMI 3")
            time.sleep(4.5)
        finally:
            arc_back()
        time.sleep(2.1)
    undo_limits(r)
    r["requests"]=len(r.get("restore_ports",[]))
    if r["requests"]:
        time.sleep(2.7)
    wait_stock()
    r["restored"]=True
