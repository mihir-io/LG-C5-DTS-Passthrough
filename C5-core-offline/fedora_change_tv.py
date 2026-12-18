"""Five seconds on Auto or Optical, with independent return to the original menu."""
def change_and_return(r):
    k,original,away=PATHS[PATH]
    require(r["menu"]==REF["menu"] and r["menu"][k]==original and
         r["menu"]["soundOutput"]=="external_arc" and r["menu"]["eArcSupport"]=="on","menu baseline")
    require({original,away}<=set(choices(k)) and r["menu"]["prevSoundOutput"] in choices("prevSoundOutput"),
            "setting unavailable")
    hz="48000" if CODEC=="DTS" else "192000"
    watch_route(r,1.6)
    signal_sample(r)
    require(r["instance"] and live_id()==r["instance"] and
         all(s[1:3]==[CODEC,hz] and s[8:10]==["On","0"] for s in r["rows"][-5:]) and
         r["signal"][-1][2]>r["signal"][0][2] and r["signal"][-1][3]==PROFILE["ports"][2] and
         r["signal"][-1][4:7]==["eARC","1","1"] and
         r["decoders"][-1][1][0][1:4]==["HDMI_PORT1","1","0"] and
         any("eARC Output Format : 1, "+hz in s for s in r["out"]),"no confirmed encoded stream")
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(rd)
        try:trip_owner(wr,PATH,r["menu"],5)
        finally:os._exit(0)
    os.close(wr)
    try:
        watch_route(r,20)
    finally:
        try:
            require(select.select([rd],[],[],12)[0],"menu owner timeout")
            r["events"],problems=json.loads(os.read(rd,4096))
            r["errors"].extend(problems)
        finally:
            os.close(rd)
            r["menu_owner"]=os.waitpid(pid,0)[1]>>8
    r["returned_menu"]=sound_items()
    require(r["returned_menu"]==r["menu"] and foreground()==LG3,"menu restoration")
