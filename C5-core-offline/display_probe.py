"""HDMI 3 display-setting trials with the existing closed-loop Fedora source."""
from fedora_probe import build, check, get, probe, source, program, checked, OUT, re, sys
from fedora_resident import once
from display_read import READ
from display_owner import assemble_display, playback

MODES={"game":("gameOptimization","on","off",6000000),"deep":("uhdDeepColor","4k","off",9200000)}
def display_observer(mode,codec):
    check(mode in MODES and codec in ("DTS","DTS_HD","PCM"),"unknown trial")
    body=build(codec).decode("ascii")
    code=source("display_trip_tv.py")
    key,normal,away,dwell=MODES[mode]
    icon=get("dispmenu-original")["icon"]["devices"]["settings"]
    for k in ("hdmiPlugIn","hdmiSignalExist","connected"):icon.pop(k,None)
    check(icon["id"]=="HDMI_3" and icon["label"]=="HDMI 3" and icon["icon"]=="HDMI_3.png"
          and not (icon["modified"] or icon["forceIcon"]),"unexpected HDMI 3 identity")
    duration=(22 if codec=="PCM" else 35) if mode=="deep" else (15 if codec=="PCM" else 23)
    src="\nDISPLAY_ICON=%r\nDISPLAY_KEY,DISPLAY_START,DISPLAY_TARGET,DISPLAY_DWELL=%r\nDISPLAY_SECONDS=%r\n"%(icon,MODES[mode],duration)
    src+=READ.split("def display_snapshot")[0]+source("renew_outputs_tv.py")+"\n"+code+"\n"
    body=once(body,"PATH='listen'","PATH="+repr(mode))
    body=once(body,"def signal_sample(r):",src+"def signal_sample(r):")
    body=once(body,"else:change_and_return(r)","else:display_trial(r)")
    body=once(body,"    t=CLOCK()\n    h=values(\"hdmi\")",'''    t=CLOCK()
    m=raw("/proc/lgtv-driver/hdmi_status/hdmi.p1").decode("ascii","replace")
    hd=[s for s in m.splitlines() if re.match(r"link_(hdmi_5v|hpd|video_width|video_height|video_vfreq|video_freq|video_color|frl_rate|video_fps|video_vfr|hdmi_mode)",s)]
    r.setdefault("display_link",[]).append([t,hd,output_ports(),[edid_digest(i) for i in (1,2,3,4)]])
    h=values("hdmi")''')
    check(body.count('KEY="tv.model.edidType"')==1 and len(re.findall(r"(?m)^KEY\b",body))==1 and "DISPLAY_KEY,DISPLAY_START" in body,"configuration key")
    check(all(k not in body for k in ("setConfigs","updateEdid","invoke_package","insmod",'"restart"')) and
          body.count("setSystemSettings")==1,"observer")
    compile(body,"<display test>","exec")
    return body.encode("ascii")
def player(mode,codec):
    if codec=="PCM":return program(codec)
    return playback(codec,mode)

def video_observer(mode,codec):
    b=display_observer(mode,codec)
    if codec=="PCM":return b
    txt=b.decode("ascii")
    txt=once(txt,repr(MODES[mode]),repr((*MODES[mode][:3],14000000)))
    if mode=="game":txt=once(txt,"DISPLAY_SECONDS=23","DISPLAY_SECONDS=35")
    compile(txt,"<display observer>","exec")
    return txt.encode("ascii")

def main(pipe,pin,tag,mode,codec,session=None):
    check(re.fullmatch("disp-"+mode+"[0-9]+",tag) and (codec=="PCM")== (session is None),"test name")
    if session:
        check(re.fullmatch("auto[0-9]+",session),"owner")
        f=OUT/("fed-"+session+".active")
        check(f.read_text()==checked(assemble_display()[0]) and not f.with_suffix(".fault").exists() and
              not f.with_suffix(".stop").exists(),"missing owner")
    probe(pipe,pin,tag,codec,mode,session,observer=video_observer(mode,codec),player_factory=lambda c:player(mode,c))
if __name__=="__main__":main(*sys.argv[1:])
