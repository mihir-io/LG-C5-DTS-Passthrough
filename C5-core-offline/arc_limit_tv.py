"""Regular ARC only. Two measured dynamic inputs, with exact preimages and readback."""
def limit_context():
    s=luna_audio("getARCState")
    info=luna_audio("getARCEDIDInfo")
    require(s.get("arcActivation")=="ARC" and s.get("audioDeviceType")=="arc" and
            s.get("arcProfile")=="AC3" and s.get("earcCapability")==["DD","PCM"] and
            info.get("arcHDMIPort")==2 and info.get("eARC") is True and
            info.get("earcSADs") in (NORMAL_AUDIO,WIDE_AUDIO) and info.get("earcSADB")=="",
            "not the direct receiver")
    out=arc_outputs()
    require(out[-1]["ArcOnOff"]=="1","ARC switch off")
    arc_path_check(out[:4])
    require(identity_services()==BASELINE["services"] and cache_check()==BASELINE["cache"],
            "HDMI service or cache changed")


def send_block(port,block,previous):
    require(port in (1,3) and type(port) is int,"source port")
    require((block==CORE_AUDIO and previous in (LINKS[port-1],WIDE_LINKS[port-1])) or
            (block==NORMAL_AUDIO and previous==CORE_LINKS[port-1]),"unsupported request")
    limit_context()
    info=edid_records()
    rows=[x for x in info["data"] if x["inputPort"]==port]
    dev=[x for x in info["deviceInfo"] if x["inputPort"]==port and x["outputType"]=="external_arc"]
    require(info.get("returnValue") is True and len(rows)==len(dev)==1 and
            rows[0]["ctrlType"]==2 and dev[0]["dynamicEdid"] is True and
            rows[0]["sads"] in (NORMAL_AUDIO,WIDE_AUDIO) and dev[0]["SADs"] in (NORMAL_AUDIO,WIDE_AUDIO)
            and rows[0]["sadb"]==dev[0]["SADB"]=="","non-dynamic source")
    require(edid_digest(port)==previous,"other EDID owner")
    values={"earc_audio":block,"hpd_reset":True}
    request_audio("updateEdid","eim",{"id":"HDMI_"+str(port),
                  "values":json.dumps(values,separators=(",",":"))})


def restrict_source(port,starting):
    require(port in (1,3) and starting in (LINKS[port-1],WIDE_LINKS[port-1]),"unrecognized starting profile")
    send_block(port,CORE_AUDIO,starting)
    deadline=CLOCK()+2600000
    while edid_digest(port)!=CORE_LINKS[port-1]:
        require(CLOCK()<deadline,"restricted EDID not confirmed")
        time.sleep(.12)


def undo_limits(report):
    # Use the stock data only if this test still owns the raw EDID.
    # Handle each port independently, including a lost reply to the first update.
    errors=[]
    for p in (3,1):
        try:
            if edid_digest(p)==CORE_LINKS[p-1]:
                require(profile()==ORIGINAL and db_digest()==BASELINE["db"] and audio_absent(),
                        "model or driver still active")
                report.setdefault("restore_ports",[]).append(p)
                send_block(p,NORMAL_AUDIO,CORE_LINKS[p-1])
        except Exception as exc:
            errors.append([p,str(exc)[:96]])
    if errors:
        report["restore_errors"]=errors


def wait_stock():
    end=CLOCK()+8500000
    while True:
        try:
            s=arc_snapshot()
            arc_link(s,1)
            require(s["model"]==ORIGINAL and s["stock"] and all(
                    s[k]==BASELINE[k] for k in ("db","menu","state","info","cache","services","controls"))
                    and [hashlib.sha256(bytes.fromhex(x)).hexdigest() for x in s["ports"]]==LINKS,
                    "stock profile not restored")
            arc_signal(s["sample"],1,"PCM",0,LINKS[0])
            return s
        except Exception:
            if CLOCK()>=end:
                raise
            time.sleep(.35)


def probe_cleanup(fd):
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    requested=select.select([fd],[],[],31)[0] and os.read(fd,1)==b"R"
    r={"requested":bool(requested)}
    undo_limits(r)
    time.sleep(2.6)
    r["after"]=wait_stock()
    return r


def limit_probe():
    for sig in (signal.SIGHUP,signal.SIGPIPE,signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,signal.SIG_IGN)
    require(audio_absent() and not any(x.startswith("c5-core-") for x in os.listdir("/tmp")),"prior session")
    s=wait_stock()
    limit_context()
    require(CLOCK()-s["begin"]<4000000,"stale baseline")
    rd,wr=os.pipe()
    pid=os.fork()
    if pid==0:
        os.close(wr)
        try:
            print(json.dumps(["cleanup",probe_cleanup(rd)]),flush=True)
            os._exit(0)
        except BaseException:
            os._exit(3)
    os.close(rd)
    r={"base":s,"applied":[]}
    try:
        for p in (3,1):
            restrict_source(p,LINKS[p-1])
            r["applied"].append(p)
        time.sleep(4)
        r["active"]=arc_snapshot()
        print(json.dumps(["active",r["active"]]),flush=True)
        require(select.select([0],[],[],10)[0] and os.read(0,1)==b"K","no source report")
        r["last"]=arc_snapshot()
    except Exception as exc:
        r["error"]=str(exc)[:120]
    finally:
        try:os.write(wr,b"R")
        finally:os.close(wr)
        r["guard"]=os.waitpid(pid,0)[1]
        print(json.dumps(["result",r]),flush=True)
