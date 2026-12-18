"""Read-only confirmation of a source stop ahead of the separate Optical control."""
def close_before_change(r):
    require(PATH=="optical" and CODEC=="DTS","unexpected pause control")
    r["pause_request"]=CLOCK()
    print('"close"',flush=True)
    require(select.select([0],[],[],4.2)[0] and os.read(0,1)==b"P","no source stop")
    r["paused"]=CLOCK()
    watch_route(r,2.4)
    signal_sample(r)
    def stopped(s):
        if s[1]!=r["instance"] or s[3:6]!=[PROFILE["ports"][2],"eARC","1"]:return False
        if PCM_GAP:
            return (s[6]=="1" and s[9:]==["PCM","48000"] and min(int(s[7]),int(s[8]))>0
                    and all(row[1:5]==["PCM","48000","HDMI_PORT1","1"] for row in r["rows"][-3:])
                    and any("eARC Output Format : 0, 48000" in line for line in r["out"]))
        return s[6]=="0" or s[7:9]==["0","0"] and s[10]=="0"
    require(all(stopped(s) for s in r["signal"][-2:]) and
            r["rows"][-1][8:10]==["On","0"] and sound_items()==r["menu"]
            and foreground()==LG3,"no quiet HDMI interval")
    r["confirmed_quiet"]=CLOCK()
