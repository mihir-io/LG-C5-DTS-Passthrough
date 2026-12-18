"""Build the two small C5 programs. Only the live one has a driver or writer."""
from core_peer import source,checked,check,ROOT,LINK
from card_trial import literal,inspect,pinned,CLI_FILE,AUDIO_FILE,ROOT as PACKAGE
from core_package import TRIAL_LINK
from cue_video import OUT
VIDEO=OUT/"C5-DTS-Core.mkv"
PIN="2f4a48a0e00a0d1c613bc289bcc1a1da61f90c91c2cfbbbe54bc5e511eeaf008"
DEX="cb926f9ebdc2633deeedfcb3c665922bd65bd982e8cc26d0777cf46939d7ecff"
FILES={"pcm.dex":(ROOT/"build/cue-pcm/classes.dex",DEX)}
MA_DEX="cf587dcb580820bb5a282a048dc711938441947782aabafbd00b4d90c5d25e11"
MA_FILES={"pcm.dex":(ROOT/"build/cue-ma/classes.dex",MA_DEX)}
SYNC_VIDEO=OUT/"C5-DTS-Sync.mkv"
SYNC_PIN="1a82dbd64a0163f2d87cee363ceb3bce899329154e08c3a04f7720cced32714d"

def sync_assets():
    import json
    data=SYNC_VIDEO.read_bytes()
    meta=json.loads((OUT/"sync.json").read_text())
    check(checked(data)==SYNC_PIN==meta["sha256"] and meta["frames"]==1320 and
          meta["flash_frames"]==list(range(420,1051,90)) and meta["packets"]==1500 and
          meta["marker_samples"]==488 and meta["marker_error_ms"]<=1.5 and
          meta["peak_s16"]==[0,0,2921,0,0,0] and len(meta["onset_residual_samples"])==8 and
          max(map(abs,meta["onset_residual_samples"]))<=48,"audible timing fixture")
    return data

def assets():
    f=FILES["pcm.dex"][0]
    check(checked(f.read_bytes())==DEX and checked(VIDEO.read_bytes())==PIN,"clip or PCM helper")
    check((f.parent/"C5Control.java").read_text().strip()==
          source("../Stage2-core/control/C5Control.java").strip().replace(LINK,TRIAL_LINK),"EDID pin")

LOOP_PIN="f954019405addb018f3ee4a198b77395a1ea1473cae7d19abeb1a1b5c725076c"
def loop_assets():
    import json
    sync_assets()
    b=(OUT/"C5-DTS-Loop.mkv").read_bytes()
    m=json.loads((OUT/"loop.json").read_text())
    check(checked(b)==LOOP_PIN==m["sha256"] and m["duration"]==610 and
          m["packets"]==56625 and m["frames"]==36600 and m["loops"]==50 and
          m["flashes"]==400 and m["source"]==json.loads((OUT/"sync.json").read_text())["payload"],
          "loop media")
    return b

def bundle(live,repeat=False,manual=False,ma=False,resident=False):
    check(not resident or ma,"resident needs the verified manual source")
    check(not manual or (live and repeat),"manual needs control link")
    check(not ma or manual,"HD requires manual control")
    if ma:
        f=MA_FILES["pcm.dex"][0]
        check(checked(f.read_bytes())==MA_DEX and (f.parent/"C5Control.java").read_text().strip()==
              source("../Stage2-core/control/C5Control.java").strip().replace(LINK,TRIAL_LINK),"MA capability helper")
    p=source("pcm_observe.py")
    a=source("card_session.py")
    r=source("card_return.py")
    text=p[:p.index("DSP =")]+p[p.index("CLOCK ="):p.index("def cget(")]
    text+=source("vlc_observe.py").split("def watch(")[0]
    text+=source("card_stock.py")+source("profile_read.py")
    text+=a[:a.index("def file_bytes(")]+a[a.index("def stock_ok("):a.index("def audit_once(")]
    text+=source("vlc_guard_tv.py")
    if live:
        text+="\nimport select,sys,base64,zlib\n"
        text+=a[a.index("def file_bytes("):a.index("def voice_path(")]
        text+=a[a.index("def audit_log("):a.index("def stock_ok(")]
        text+=a[a.index("def audit_once("):a.index("def supervised_card(")]
        text+=r[r.index("def read_counters("):r.index("def revoke_and_check(")]
        text+=source("core_session.py")+source("core_profile.py").split("def notify(")[0]
        text+=source("vlc_run_tv.py")
        if repeat:text+=source("vlc_repeat_tv.py")
        if manual:text+="\nVLC_MANUAL=True\n"
        if ma:
            text+="\nVLC_MA=True\n"
            text+=source("setting_read.py").split("def choices(")[0]
            text+=source("resident_watch.py" if resident else "optical_guard.py")
            text+=source("input_switch_tv.py").split("def menu_check(")[0].replace('"getAppInfo","launch"','"getAppInfo"')
            check("setSystemSettings" not in text and '"launch"' not in text,"no menu or input control")
        text+="\nvlc_trial(VideoSession("+literal(pinned(PACKAGE,"audio-control.txt",CLI_FILE))+"," + \
             literal(pinned(PACKAGE,"earc-audio.elf-data",AUDIO_FILE))+"))\n"
    else:
        text+='\nnotify("base",preflight())\n'
        check(all(x not in text for x in ("setConfigs","restart","--dts","file_bytes","invoke_package"))
              and "rmmod" not in text.replace('os.access("/sbin/rmmod",os.X_OK)',""),"read only")
    check(all(x not in text for x in ("insmod","cset","amixer","/dev/snd","/proc/aaudio",
        "dot_module","mixer_request","cget(","voice_path(")),"passive monitor scope")
    check(text.count('["/sbin/rmmod","earc_route"]')==int(live),"removal scope")
    compile(text,"<C5>","exec")
    return text.encode("ascii")

def profile_control():
    """Build the middle condition with the existing owner and no driver payload."""
    text=bundle(False).decode("ascii").split('notify("base",preflight())')[0]
    session=source("core_session.py")
    vlc=source("vlc_run_tv.py")
    release=source("vlc_repeat_tv.py")
    text+="\nimport sys,select\n"
    text+=session[session.index("def send_result("):session.index("def invoke_package(")]
    text+=source("core_profile.py").split("def notify(")[0]
    text+=release[release.index("def repeat_release("):release.index("def switch_sample(")]
    text+=vlc[vlc.index("def ack("):vlc.index("def listen(")]
    text+=source("setting_read.py").split("def choices(")[0]
    text+=source("input_switch_tv.py").split("def menu_check(")[0].replace('"getAppInfo","launch"','"getAppInfo"')
    text+=source("resident_watch.py")
    text+=source("mat_profile_tv.py")
    text+=vlc[vlc.index("def vlc_trial("):]+"\nvlc_trial(None)\n"
    check(not any(x in text for x in ("file_bytes","invoke_package","--dts","insmod",
            "driver_owner","amixer","/proc/aaudio","setSystemSettings",'"launch"')) and
          text.count("def profile_owner(")==1,"profile-only control scope")
    compile(text,"<C5 profile only>","exec")
    return text.encode("ascii")
