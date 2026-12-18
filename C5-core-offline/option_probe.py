"""Bounded C5 sound menu tests against a silent Fedora HDMI 3 source."""
from fedora_probe import build, probe, source, check, sys, re, OUT, get, checked, program
from fedora_resident import once

TESTS={"inpcm":("inputAudioFormatHDMI3","bitstream","pcm"),
       "outpcm":("soundOutputDigital","passThrough","pcm"),
       "speaker":("soundOutput","external_arc","tv_speaker"),
       "earc":("eArcSupport","on","off"),
       "sync":("avSyncBypassInput","off","on")}

def observer(codec,path):
    check(codec in ("PCM","DTS","DTS_HD") and path in TESTS,"scope")
    body=build(codec).decode("ascii")
    extra=source("setting_read.py").split("def choices(")[1].split("def sound_snapshot(")[0]
    code="\nTARGET="+repr(TESTS[path])+"\ndef choices("+extra+source("renew_outputs_tv.py")+"\n"+source("option_trip_tv.py")
    body=once(body,"PATH='listen'","PATH="+repr(path))
    body=once(body,'        r["front"]=foreground()', '''        r["front"]=foreground()
        if r["front"]==LG3:
            r["hdmi_menu"]=sound_call("getSystemSettings",{"category":"other",
                "keys":["uhdDeepColor","gameOptimization"]})''')
    body=once(body,"def signal_sample(r):",code+"\ndef signal_sample(r):")
    if path in ("speaker","earc"):
        body=once(body,"18 if CODEC==\"PCM\" else 30","18 if CODEC==\"PCM\" else 36")
    body=once(body,"    t=CLOCK()\n    h=values(\"hdmi\")",'''    t=CLOCK()
    r.setdefault("port_state",[]).append([t,output_ports(),[edid_digest(i) for i in (1,2,3,4)]])
    h=values("hdmi")''')
    check(body.count("setSystemSettings")==1 and all(k not in body for k in
          ("setConfigs","service_update(","updateEdid","invoke_package","insmod",'"restart"')),"scope")
    compile(body,"<sound setting probe>","exec")
    return body.encode("ascii")

def run(pipe,pin,tag,codec,path,session=None):
    check(re.fullmatch("opt-[a-z0-9-]+",tag) and ((codec=="PCM")== (not session)),"test")
    player=program
    if session:
        from option_resident import phased as prepare, source_for
        check(re.fullmatch("auto[0-9]+",session),"owner")
        f=OUT/("fed-"+session+".active")
        check(f.read_text()==checked(prepare()[0]) and not f.with_suffix(".fault").exists() and
              not f.with_suffix(".stop").exists(),"session")
        player=lambda fmt:source_for(fmt,path)
    probe(pipe,pin,tag,codec,path,session,observer=observer(codec,path),player_factory=player)
    t=get("fed-"+tag).get("tv",{})
    print("Selected input",t.get("options_before"),t.get("available"))
    print("EDID",[(round((z[0]-t["start"])/1e6,2),z[3][:10],z[4])
        for i,z in enumerate(t.get("signal",[])) if i==0 or z[3:5]!=t["signal"][i-1][3:5]])
    print("Restoration",t.get("options_after")==t.get("options_before"),
          t.get("before")==t.get("after"))
if __name__=="__main__":run(*sys.argv[1:])
