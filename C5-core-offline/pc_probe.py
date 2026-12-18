"""Isolate HDMI 3 PC mode without marking its EIM device label as edited."""
from display_probe import display_observer, once, get, source, check, program, probe, checked, OUT, sys, re

def pc_observer(codec):
    b=display_observer("game",codec).decode("ascii")
    old=get("dispmenu-original")["other"]["values"]["hdmiPcMode"]
    b=once(b,"PATH='game'","PATH='pc'")
    b=once(b,"('gameOptimization', 'on', 'off', 6000000)","('hdmiPcMode', False, True, 7800000)")
    b=b[:b.index("def d_status():")]+"PC_ORIGINAL="+repr(old)+"\n"+source("pc_control_tv.py")+"\n"+b[b.index("def d_child("):]
    b=once(b,"        event(\"held\",d_status())","        event(\"held\",d_status())\n        event(\"picture\",d_read())")
    b=once(b,"    m=raw(\"/proc/lgtv-driver/hdmi_status/hdmi.p1\")",'''    pq=raw("/proc/lgtv-driver/vpq/pq-status").decode("ascii","replace").splitlines()
    scaler=raw("/proc/lgtv-driver/scaler/main.p0").decode("ascii","replace").splitlines()
    r.setdefault("pc_status",[]).append([t,[s for s in pq if s.startswith("VPQ_BLACK_LEVEL=")],
                    [s for s in scaler if s.startswith(("connect_src=","rgb444="))]])
    m=raw("/proc/lgtv-driver/hdmi_status/hdmi.p1")''')
    check(b.count("setSystemSettings")==1 and "setDeviceInfo" not in b and "updateEdid" not in b,"PC scope")
    compile(b,"<HDMI 3 PC mode>","exec")
    return b.encode("ascii")

def main(pipe,pin,tag,codec,session=None):
    check(re.fullmatch("disp-pc[0-9]+",tag) and (codec=="PCM")== (session is None),"PC trial name")
    player=program
    if session:
        from display_owner import assemble_display, playback
        check(re.fullmatch("auto[0-9]+",session),"owner")
        f=OUT/("fed-"+session+".active")
        check(f.read_text()==checked(assemble_display()[0]) and not f.with_suffix(".fault").exists() and
              not f.with_suffix(".stop").exists(),"owner inactive")
        player=lambda c:playback(c,"pc")
    probe(pipe,pin,tag,codec,"pc",session,observer=pc_observer(codec),player_factory=player)
if __name__=="__main__":main(*sys.argv[1:])
