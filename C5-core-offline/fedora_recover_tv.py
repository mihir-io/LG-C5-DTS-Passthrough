"""One controlled capability refresh after webOS has returned to Pass Through."""
def reconnect_source(r):
    require(not r["errors"] and not r["menu_owner"] and r["instance"] and PATH in ("auto","optical"),
            "not an eligible menu return")
    require(any(k=="target" and v[0]==PATHS[PATH][2] for t,k,v in r["events"]) and
            any(k=="return_reply" and v for t,k,v in r["events"]),"missing setting acknowledgement")
    def validate(digest):
        x=controls()
        require(x["front"]==LG3 and not x["absent"] and live_id()==r["instance"] and
            all(x[k]==REF[k] for k in ("services","cache","menu")) and
            all(x[k]==v for k,v in PROFILE.items() if k!="ports") and
            x["ports"]==PROFILE["ports"][:2]+[digest]+PROFILE["ports"][3:] and
            read_state()[8:10]==["On","0"],"not a settled return")
        dynamic_target(x["edid"])
        return x["ports"]
    require(len(r["signal"])>=4 and all(s[1]==r["instance"] and s[3:5]==[STOCK3,"eARC"]
            for s in r["signal"][-3:]),"EDID was not reset")
    r["stock_after_setting"]=validate(STOCK3)
    r["renew"]=CLOCK()
    service_update(3,BLOCKS[TRIAL],True)
    watch_route(r,2.75)
    r["trial_after_setting"]=validate(PROFILE["ports"][2])
    r["reopen"]=CLOCK()
    print('"reopen"',flush=True)
    watch_route(r,10.9)
    r["end_profile"]=validate(PROFILE["ports"][2])
