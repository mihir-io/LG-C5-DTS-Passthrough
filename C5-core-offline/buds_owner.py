"""Recognize the measured single-device Bluetooth output while keeping eARC the only DTS route."""
from display_owner import assemble_display,once,check,get,source,sys,owner,STOCK
from option_resident import PROFILES
from buds_probe import monitor,checked
from verify_fedora import nhk
def control():
    r=get("fed-bt-pcm2")
    t=r["tv"]
    nhk(r["nhk"])
    check(not r["exit"] and not r["errors"] and not t["errors"] and not t["guard"] and not t["menu_owner"]
          and t["codec"]=="PCM" and t["instance"]==0 and t["options_before"]==t["options_after"] and
          checked(monitor("PCM"))==r["code"] and t["front"]=="com.webos.app.hdmi3","stock Bluetooth trial")
    check([v for u,k,v in t["events"] if k=="connect"]==[True] and
          len([1 for u,k,(x,route,out) in (z for z in t["events"] if z[1]=="bluetooth")
              if x["valid"] and x["playing"] and x["source"] and x["a2dp"] and x["kind"]=="bt_audio" and
              route=="bt_soundbar" and out==["Off","1"]])>=3,"Bluetooth not active")
    check({x[3] for x in t["signal"]}=={STOCK,PROFILES["speaker"][0]} and
          t["profile3"]==[STOCK,0,0] and t["final"][8:10]==["On","0"] and
          t["restored"][1:12]==get("buds-pre")["row"][1:12],"eARC control")
    return t

def assemble_buds():
    control()
    s,ref=assemble_display()
    b=s.decode("ascii")
    # The stock Buds switch and the TV Speaker switch have the same two
    # HDMI capability blocks and ARC port phases. Keep separate mode names.
    b=once(b,"OPTION_EDID="+repr(PROFILES),"OPTION_EDID="+repr(dict(PROFILES,buds=PROFILES["speaker"])))
    b=once(b,'("tv_speaker","passThrough","on","bitstream"):"speaker"}',
             '("tv_speaker","passThrough","on","bitstream"):"speaker",\n       ("bt_soundbar","passThrough","on","bitstream"):"buds"}')
    b=once(b,'["tv_speaker","passThrough","on"]) and',
             '["tv_speaker","passThrough","on"],["bt_soundbar","passThrough","on"]) and')
    b=once(b,'in ("orei","earc","speaker") and x["ports"]==NATIVE_PORTS',
             'in ("orei","earc","speaker","buds") and x["ports"]==NATIVE_PORTS')
    b=once(b,'if gap["mode"]!="speaker" or gap.get("split"):return',
             'if gap["mode"] not in ("speaker","buds") or gap.get("split"):return')
    b=once(b,'block in OPTION_EDID["speaker"]','block in OPTION_EDID[gap["mode"]]')
    check(all(b.count(k)==s.count(k.encode()) for k in ("setSystemSettings","service_update(","setConfigs",
          "updateEdid","insmod",'"launch"')) and source("core_session.py") in b and
          not any(k in b for k in ("btaudiosrc","removePairedDevice",'"restart"')),"scope")
    compile(b,"<Bluetooth transition>","exec")
    return b.encode("ascii"),ref

if __name__=="__main__":owner(*sys.argv[1:],prepare=assemble_buds)
