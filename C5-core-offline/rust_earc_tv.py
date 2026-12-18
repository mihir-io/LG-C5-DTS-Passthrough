"""Read-only event translation. Only the existing driver owner can release leases."""
def rs_id():
    return os.stat(MODULE).st_ino

def rs_route(row,front,menu,power,h,block,count):
    return dict(front=front or "other",menu=list(menu[:3]),codec=h["Codec"],hz=h["SamplingRate"],
        decoder=row[3],started=row[4],mute=row[7],hardware=row[8],output_mute=row[9],
        clock=[h[k] for k in ("HDMIConnected","AudioData","N","CTS")],profile=block,
        activation="eARC" if row[8]=="On" else "None",cables=list(power),accepts=count)

def rs_observe(st,row,counters):
    # Use the fresh fast sample while an early callback is being resolved.
    gap=st.get("option",{})
    if gap.get("timing_window",{}).get("candidate"):
        native.renew=False
        return
    power=cable_levels()
    front=st.get("selected") or "other"
    menu=st.get("menu",JOIN_CANARY)
    if gap:
        # On a deliberate detour the normal background menu poll is stopped.
        # The existing input sampler is the source of the most recent readback.
        menu=gap.get("rs_menu",menu)
    if st.get("physical") or st.get("display"):
        front="other"
    block=edid_digest(int(front)) if front in ("1","3") else ""
    h=values("hdmi")
    event=rs_route(active_row(list(row)),front,menu,power,h,block,counters["hd_status_accepts"])
    ans=native.send(rs_id(),"route",["suspend","hold","wait","stock","core","hd"],
        route=event)
    st["rust_phase"]=ans["action"]

def rs_early(gap,confirm=False):
    w=gap.get("timing_window",{})
    if not w.get("arm"):return
    sample,arm,back,count,identity=w["arm"]
    # LG can return several valid readbacks before the first callback.
    # Follow each replacement, then freeze the last one at the callback.
    if w.get("rs_arm")!=w["arm"]:
        require(rs_id()==identity,"Rust arm identity")
        native.send(identity,"arm",["armed"],window=dict(sample=sample,armed=arm,back=back,count=count))
        w["rs_arm"]=list(w["arm"])
    if not w.get("candidate"):return
    h=values("hdmi")
    r=rs_route(active_row(read_state()),"3",JOIN_CANARY,cable_levels(),h,
               edid_digest(3),statnum("hd_status_accepts"))
    if not w.get("rs_first"):
        initial=dict(r,clock=["1","1"]+w["clock_pair"],codec=w["clocked"][0],hz=w["clocked"][1],
            hardware=w["initial_ports"][3][0],output_mute=w["initial_ports"][2][2])
        native.send(rs_id(),"candidate",["hold"],route=initial,observed=w["candidate"])
        w["rs_first"]=True
    if w.get("hardware_on") and not w.get("rs_on"):
        native.send(rs_id(),"candidate",["hold"],route=r,observed=w["hardware_on"])
        w["rs_on"]=True
    if confirm:
        native.send(rs_id(),"confirm",["check_output"],route=r)

def rs_output(gap,row,h,logs):
    w=gap.get("timing_window",{})
    if not w.get("candidate"):
        live=rs_route(row,"3",JOIN_CANARY,cable_levels(),h,edid_digest(3),statnum("hd_status_accepts"))
        native.send(rs_id(),"route",["core","hd"],route=live)
    native.send(rs_id(),"proof",["verified"],start=gap["return_at"],codec=row[1],slot=0,log=logs)

def rs_repair(job,profile,out,port,menu,allowed):
    t=job.setdefault("rs_start",out[0])
    q=dict(kind=job["mode"],start=t,count=job.setdefault("rs_count",statnum("hd_status_accepts")),
           profile=profile,port=port,pins=cable_levels(),menu=menu,measured=out[0],
           optical=out[1][:4],output=out[2][:3],earc=out[3][0])
    return native.send(rs_id(),"repair",allowed,check=q,current=statnum("hd_status_accepts"))

def rs_observe_profile(job,block):
    out=output_ports()
    # start at the time of the first stable read, never before the excursion
    job.setdefault("rs_start",out[0])
    rs_repair(job,block,out,"3",JOIN_CANARY,["observe"])

def rs_publish(job,out,port,menu):
    answer=rs_repair(job,FED_ORIG,out,port,menu,["publish"])
    require(answer["block"]==BLOCKS[TRIAL] and answer["port"]==3,"Rust repair target")

def rs_rejoined(job,block):
    out=output_ports()
    allowed=["observe","rejoin"] if job.get("armed") else ["rejoin"]
    return rs_repair(job,block,out,"3",JOIN_CANARY,allowed)["action"]=="rejoin"
