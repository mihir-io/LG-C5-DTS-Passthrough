"""PC-only construction. Fixed package and devices, no generic loader."""
from core_peer import OUT,ROOT,code,source,checked,check,LINK,IEC
from card_trial import literal,inspect,pinned,CLI_FILE,AUDIO_FILE,ROOT as PACKAGE
import json
TRIAL_LINK="dbae8a2490cc580b8c73a89ebee8664ee812e8b108e2dfe766699f328f4c60ae"
PIN="d4e40a8489fffa72788d27a0ca56ba18f7b127dbebbf1b71668381bd99933c61"
FILES={"peer.dex":(ROOT/"build/core-dts/classes.dex",PIN),
       "silent.iec":(ROOT.parent/"Stage2-core/silent.iec",IEC)}
LONG_PIN="afe358d07d4e105a905dcf3c4d59c919a4dd4ef3c07e8034105c48467c996809"
LONG_FILES=dict(FILES,**{"peer.dex":(ROOT/"build/long-core/classes.dex",LONG_PIN)})
def build(live,extended=False):
    inspect()
    check(json.loads((OUT/"stock-iec.json").read_text())["clean"],"prior return")
    files=LONG_FILES if extended else FILES
    if extended:
        from verify_core_live import verify
        verify(json.loads((ROOT/"core-live.json").read_text()))
    for f,digest in files.values():check(checked(f.read_bytes())==digest,"source changed")
    check((files["peer.dex"][0].parent/"C5Control.java").read_text().strip()==
          source("../Stage2-core/control/C5Control.java").strip().replace(LINK,TRIAL_LINK),"EDID pin")
    sh=source("card_session.py")
    base=source("pcm_observe.py")+source("card_stock.py")
    if live:
        base=code()+sh[:sh.index("def supervised_card(")]+source("core_session.py")
        args="EarcSession("+literal(pinned(PACKAGE,"audio-control.txt",CLI_FILE))+"," + \
              literal(pinned(PACKAGE,"earc-audio.elf-data",AUDIO_FILE))+")"
    else:
        base+="\nimport signal,sys,select,socket\n"+sh[:sh.index("def file_bytes(")]
        base+=sh[sh.index("def audit_log("):sh.index("def diagnostic_result(")]
        drv=source("core_session.py")
        base+=drv[drv.index("def send_result("):drv.index("def invoke_package(")]
        args="None"
    text=base+source("profile_read.py")
    prof=source("core_profile.py")
    if not live:
        prof=prof[prof.index("def profile_owner("):]
        check("setConfigs" not in text+prof and "cset" not in text+prof and
              '"/sbin/rmmod","earc_route"' not in text+prof,"preview")
    text+=prof+"\nimport base64,zlib\n"
    text+="EXTENDED_CORE="+str(extended)+"\n"
    check("insmod" not in text and text.count("cset")==int(live) and
          text.count('["/sbin/rmmod","earc_route"]')==int(live),"scope")
    compile(text+"\ncombined("+args+",[],False)\n","<combined>","exec")
    return text,args
if __name__=="__main__":
    for flag in (False,True):
        txt,arg=build(flag)
        print(flag,len(txt),len(arg),checked((txt+arg).encode()))
