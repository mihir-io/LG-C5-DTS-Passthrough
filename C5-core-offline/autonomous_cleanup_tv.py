"""Correct a stale per-input LG service record once, only after full driver/model rollback."""
def final_record_sync(r,baseline):
    x=controls()
    require(x["absent"] and x["front"]==HOME and x["menu"]==REF["menu"] and
            all(x[k]==REF[k] for k in ("services","cache")) and
            all(x[k]==v for k,v in baseline.items()),"unconfirmed rollback before cache sync")
    port,=[v for v in x["edid"]["data"] if v["inputPort"]==3]
    if port["ctrlType"]==2 and port["sads"]==BLOCKS[ORIGINAL]:return
    require(port["ctrlType"]==2 and port["sads"]==BLOCKS[TRIAL] and port["sadb"]=="835f0000" and
            cable_levels()==(1,1) and audio_absent(),"unrecognized HDMI cache")
    rd,wr=os.pipe()
    child=os.fork()
    if not child:
        os.close(wr)
        try:
            if select.select([rd],[],[],15)[0] and os.read(rd,1)==b"D":os._exit(0)
            if foreground() in (HDMI_THREE,WEBOS_HOME):lg_app("launch",1)
            os._exit(2)
        except BaseException:os._exit(3)
    os.close(rd)
    r["stock_selection"]=[CLOCK()]
    try:
        require(foreground()==HOME and lg_app("launch",3)["ok"],"select stock HDMI 3")
        for _ in range(10):
            time.sleep(.52)
            if foreground()==HDMI_THREE:
                v,=[v for v in edid_records()["data"] if v["inputPort"]==3]
                if v["sads"]==BLOCKS[ORIGINAL] and v["ctrlType"]==2:break
        time.sleep(1.2)
    finally:
        try:
            if foreground() in (HDMI_THREE,WEBOS_HOME):require(lg_app("launch",1)["ok"],"return NHK")
            for _ in range(10):
                if foreground()==HOME:break
                time.sleep(.3)
            require(foreground()==HOME,"stock input return")
            os.write(wr,b"D")
        finally:
            os.close(wr)
            r["stock_selection"].extend([CLOCK(),os.waitpid(child,0)[1]>>8])
