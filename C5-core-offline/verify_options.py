"""Verify the menu experiments from local recordings without device connections."""
from verify_fedora import get, check, nhk, source, BASE, STOCK, TRIAL, profile, read, CUE, verify_stock
from verify_renew import time_of
from verify_join import session
from fedora_probe import checked
from option_probe import TESTS, observer
from option_resident import prepare, phased, PROFILES, source_for
from cec_probe import cec_observer
from earc_option import handshake
from earc_probe import observe_levels
from join_resident import native_profile
from advert_sim import sha,replace,OLD,NEW
import json

CASES={"in":"inpcm","out":"outpcm","arc":"earc","spk":"speaker","sync":"sync","cec":"cec"}
def normal(x):
    x["edid"]["data"].sort(key=lambda item:item["inputPort"])
    return x

def menu(n):
    record=get("fed-opt-"+n)
    t=record["tv"]
    mode=CASES[n.rstrip("0123456789")]
    ev={k:(t,v) for t,k,v in t["events"]}
    check(not (record["errors"] or record["exit"] or t["guard"] or t["errors"] or t["menu_owner"]),
          "guard or trial error "+n)
    if n in ("arc3","arc2"):
        # LG changed HDMI 1's EDID on the subsequent selection. Verify that
        # intermediate event and the eventual NHK playback separately.
        app,frames,digest=record["nhk"]
        check(app["app"]=="NHK" and digest==t["after"]["ports"][0],"Onn state after eARC")
        if app["started"]:check(frames[1]>frames[0],"NHK frames")
        nhk(get("options-nhk-"+("20" if n=="arc3" else "21")))
    else:nhk(record["nhk"])
    if mode=="cec":
        initial,target="on","off"
        check(ev["off"][1]==["off","on"] and ev["restored_cec"][1]==t["cec_after"]==["on","on"] and
              ev["target"][1]==t["options_before"],"CEC did not follow the stock route")
    else:
        k,initial,target=TESTS[mode]
        check(t["options_before"][k]==initial and ev["target"][1][k]==target,"option values "+n)
    check(t["path"]==mode and t["front"]=="com.webos.app.hdmi3" and
          t["options_before"]==t["options_after"]==ev["settled"][1]
          and ev["request"][1]==target and ev["return"][1]==initial and ev["reply"][1] and ev["return_reply"][1]
          and 5000000<=ev["return"][0]-ev["request"][0]<5800000,"setting "+n)
    check(t["restored"][1:12]==get("options-pre")["row"][1:12],"PCM return "+n)
    return record,t,ev["request"][0],ev["return_reply"][0]

def control(tag):
    r,t,start,back=menu(tag+"0")
    check(not t["instance"] and t["codec"]=="PCM" and normal(t["before"])==normal(t["after"]),"stock")
    check(t["signal"][0][3]==t["signal"][-1][3]==STOCK,"stock return")
    if tag in ("sync","cec"):
        check(all(s[3]==STOCK for s in t["signal"]) and
              all(v[1:3]==["PCM","48000"] for v in t["rows"] if v[0]>start),"sync control")
    else:
        x=PROFILES[t["path"]][0]
        check(any(start<s[0]<back and s[3]==x for s in t["signal"]),"no known reduced block")
    if tag in ("arc","spk"):
        check(any(s[0]>start and s[8]=="Off" for s in t["rows"]) and
              t["rows"][-1][8:10]==["On","0"],"no eARC transition")

def live(n,owner=None):
    r,t,start,back=menu(n)
    case=t["path"]
    codec=t["codec"]
    expected="DTS_HD" if n.endswith("1") or n=="arc3" else "DTS"
    hz,ch=("192000","8") if codec=="DTS_HD" else ("48000","2")
    steady=case in ("sync","cec")
    monitor=cec_observer(codec) if case=="cec" else observer(codec,case)
    if case=="earc":monitor=observe_levels(codec)
    check(codec==expected and r["code"]==checked(monitor)
          and r["source"]==checked(source_for(codec,"speaker" if case=="cec" else case)),"programs "+n)
    check(t["instance"] and all(s[1]==t["instance"] for s in t["signal"]) and
          t["hdmi_menu"]["returnValue"] and t["hdmi_menu"]["dimension"]=={"gameInput":"hdmi3"} and
          t["hdmi_menu"]["settings"]["uhdDeepColor"]=="4k","input or module "+n)
    peer=r["fed"]
    events=peer["events"]
    heads=[i for i,(k,v) in enumerate(events) if k=="ready"]
    tails=[i for i,(k,v) in enumerate(events) if k=="done"]
    outputs=[time_of(l) for l in t["out"] if "eARC Output Format : 1," in l]
    check(len(outputs)==len(heads)==len(tails)==(1 if steady else 2) and outputs[0]<start,"stream count "+n)
    for i,ts in enumerate(outputs):
        source(dict(peer,events=events[heads[i]:tails[i]+1]),codec,not steady and not i)
        check(any(time_of(l)==ts and l.endswith("eARC Output Format : 1, "+hz) for l in t["out"])
              and any(0<=time_of(l)-ts<10000 and "ARC ??? "+ch+" ch" in l and hz+" Hz" in l
              for l in t["out"]),"encoded callback "+n)
    initial=t["signal"][0][2]
    end=t["return"]
    check(t["profile3"]==[TRIAL,t["instance"],initial+len(outputs)] and
          not any(s[2]>initial+1 for s in t["signal"] if s[0]<back),"counter "+n)
    if not steady:
        check(outputs[-1]>back and any(k=="edid" and v[1]==TRIAL for k,v in events)
              and any(start<s[0]<end and s[3] in PROFILES[case] for s in t["signal"]),"handshake "+n)
    if case in ("earc","speaker"):
        check(any(start<s[0]<outputs[-1] and s[8]=="Off" for s in t["rows"]) and
              all(s[2]==initial+1 for s in t["signal"] if start<s[0] and s[4]=="None"),"eARC off "+n)
    if case=="speaker":
        check(any(start<ts<back and ports[2][:3]==["0","0","1"] for ts,ports,_ in t["port_state"]),
              "speaker fallback "+n)
    late=outputs[-1]+1800000 if not steady else start-600000
    rows=[s for s in t["rows"] if late<s[0]<end]
    stamps=[s for s in t["signal"] if late<s[0]<end]
    check(len(rows)>15 and len({s[-1] for s in rows})==1 and
          all(z[1:5]==[codec,hz,"HDMI_PORT1","1"] and z[7:10]==["0","On","0"] for z in rows)
          and len(stamps)>=4 and all(z[2:7]==[initial+len(outputs),TRIAL,"eARC","1","1"] and
            min(map(int,z[7:9]))>0 and z[9:]==[codec,hz] for z in stamps),"late clocks or underflow "+n)
    check(not any("eARC Output Format : 0," in l and outputs[-1]<time_of(l)<end for l in t["out"]),
          "PCM interruption "+n)
    changes=[s for prev,s in zip(t["rows"],t["rows"][1:]) if start<s[0]<end and s[-1]!=prev[-1]]
    if steady:check(not changes,"counter changed during continuous output "+n)
    if n in ("arc2","spk3"):
        stale=[s for s in t["signal"] if back<s[0]<outputs[-1] and s[7:]==["0","0","DTS","0"]]
        check(len(stale)>10 and len({s[-1] for s in changes if stale[0][0]<=s[0]<=stale[-1][0]})>5
              and t["rows"][-1][0]-changes[-1][0]>8000000,"underflow window "+n)
    refresh=None
    if owner:
        ev=[(ts,k,v) for ts,k,v in owner["core"]["resident"].get("edid_events",[]) if start<=ts<end]
        refresh=sum(k=="send" for ts,k,v in ev)
        if steady:check(not ev,"unexpected repair")
        else:
            rejoin,=[(ts,v) for ts,k,v in ev if k=="rejoined"]
            check(rejoin[1]==[case,t["instance"],bool(refresh),initial+1] and refresh<=1 and
                  back<rejoin[0]<outputs[-1] and all(ts>back for ts,k,v in ev if k=="send"),
                  "supervisor "+n)
            if case=="earc":
                low,high=[ts for ts,k,v in ev if k in ("earc signal low","earc signal high")]
                check(not refresh and back<low<high<rejoin[0] and high-low<2100000 and
                      any(ts>back and pair==[0,0] for ts,pair in t["levels"]) and
                      t["sink_loss"][0][1:]==[t["front"],t["options_before"]] and
                      any(k=="LG regenerated DTS" and v==native_profile(get("options-pre"))["NATIVE_PORTS"]
                          for ts,k,v in ev),"eARC handshake "+n)
        if case in ("earc","speaker"):
            w,=[w for w in owner["core"]["optical_counters"] if start<w["start"]<outputs[-1]]
            check(w["samples"]>50 and "rejected" not in w and
                  {v[-1] for ts,v in w["changes"]}=={initial+1},"off-path acceptance")
            if w["changes"][-1][1][1]-w["changes"][0][1][1]>12:
                at,split=w["speaker_return"]
                check(case=="speaker" and back<at<w["last"] and 0<=split-w["changes"][0][1][1]<=8 and
                      0<=w["changes"][-1][1][1]-split<=8,"unvalidated second routing phase")
    return dict(tag=n,codec=codec,instance=t["instance"],return_s=None if steady else round((outputs[-1]-back)/1e6,3),
                stable_samples=len(rows),clocks=len(stamps),repairs=refresh)

def verified_owner(number,base):
    owner=session(number)
    code={18:prepare,19:phased}.get(number,handshake)
    check(owner["session"]==checked(code()[0]) and not owner["exit"] and not owner["errors"]
          and owner["base"]["before"]==owner["end"]["final"]==base["profile"]
          and owner["profile"]["temporary"]==profile(base) and owner["fed"]==STOCK
          and owner["end"]["restored"] and not owner["core"]["driver"]["counters"]["app_overrides"],
          "owner rollback "+str(number))
    if owner["nhk"][0]["started"]:nhk(owner["nhk"])
    else:check(owner["nhk"][0]["app"]=="NHK" and owner["end"]["templates_reset"][1:]==[True,0],
               "unexpected background pause")
    errors=owner["core"]["errors"]
    if number==18:
        check(set(errors)=={"ValueError optical activity budget"},"first speaker stop")
        stopped=get("fed-opt-spk2")["tv"]
        w=owner["core"]["optical_counters"][-1]
        a,b=w["changes"][0][1],w["changes"][-1][1]
        check(stopped["errors"]==["controller stopped"] and stopped["events"][-1][1:]==
              ["settled",stopped["options_before"]] and w["samples"]==401 and b[1]-a[1]==13 and
              {v[3] for t,v in w["changes"]}=={13},"unexpected off-path activity")
    elif number==19:
        check(errors==["unrelated input, menu or receiver change"],"first eARC stop")
        stopped=get("fed-opt-arc1")["tv"]
        check(stopped["errors"]==["controller stopped"] and stopped["events"][-1][1:]==
              ["settled",stopped["options_before"]] and not stopped["menu_owner"] and
              len(owner["core"]["optical_counters"][-1]["changes"])==1,"eARC stop rollback")
    else:check(not errors,"supervisor error "+str(number))
    if number>=19:
        end=owner["end"]
        check(end["templates_reset"][1:]==[True,0] and end["stock_selection"][-1]==0,"template return")
    return owner

def native_return(t,base):
    # HDMI 3 received the LG-native template first. On selecting HDMI 1,
    # webOS updated the other active source to the same DTS profile.
    before,after=normal(t["before"]),normal(t["after"])
    expected=native_profile(base)
    ports=expected["NATIVE_PORTS"].copy()
    ports[0]=sha(replace(bytes.fromhex(base["ports"][0]),OLD,NEW))
    controls=expected["NATIVE_CONTROLS"]
    controls[0]["sads"]=NEW
    check(after["ports"]==ports and after["templates"]==expected["NATIVE"] and
          after["edid"]["data"]==controls and after["edid"]["returnValue"] and
          all(before[k]==v for k,v in after.items() if k not in ("ports","edid","templates")),
          "LG native return")
    arc=sorted((d for d in after["edid"]["deviceInfo"] if d["outputType"]=="external_arc"),
               key=lambda d:d["inputPort"])
    check([d["inputPort"] for d in arc]==[1,2,3,4] and
          [d["SADs"] for d in arc]==expected["NATIVE"] and
          all(d["dynamicEdid"] and d["SADB"]=="835f0000" for d in arc),"LG native ARC records")

def final_checks(base):
    verify_stock(base,["options-back18","options-back19","options-back20","options-back21","options-final"])
    check(normal(base)["edid"]==normal(get("options-final"))["edid"],"webOS input records")
    f=get("fedora-options-final")
    check(f["digest"]==STOCK and f["edid"]==base["ports"][2],"Fedora EDID")
    ports=get("deep-final")["ports"]
    p=ports["hdmi3"]
    keys={d["key"]:d for d in get("deep-final")["meta"]["other"]}
    deep=keys["uhdDeepColor"]
    legacy=keys["uhdDeepColorHDMI3"]["ui"]
    check(deep["dimension"]==["gameInput"] and deep["ui"]["visible"] and deep["ui"]["active"]
          and not legacy["visible"] and not legacy["active"],"Deep Color control selection")
    check(ports==get("deep-selected")["ports"] and p["returnValue"] and
          p["dimension"]=={"gameInput":"hdmi3"} and p["settings"]["uhdDeepColor"]=="4k","Deep Color")
    old,new=[get("options-"+tag) for tag in ("initial","endmenu")]
    check(old["categories"]==new["categories"] and old["front"]==new["front"] and new["stock"],"menu restore")
    n=read(CUE,"mat-nhk-stock-42")
    check(n["state"]==BASE and n["moving"] and n["onn"]["hdmi"]=="stock" and
          n["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK PCM")
    pair=[get("health-options-"+tag) for tag in ("end","stable")]
    for h in pair:
        check(h["services"]==base["services"] and h["ram_clear"] and h["removed"] and not h["faults"]
              and h["row"][1:12]==base["row"][1:12] and "NRestarts=0" in h["audiod.service"]
              and h["audiod.service"]==get("health-autonomous-stable")["audiod.service"], "stock health")
    interval=pair[1]["clock"]-pair[0]["clock"]
    check(interval>=20000000 and pair[0]["row"][-1]==pair[1]["row"][-1],"PCM stability")
    return dict(pcm_s=round(interval/1e6,3),hdmi3=p["settings"]["uhdDeepColor"],restored=True)

def verify():
    base=get("options-pre")
    for key in CASES:control(key)
    extra,t,start,back=menu("arc00")
    check(extra["code"]==checked(observe_levels("PCM")) and not t["instance"] and
          normal(t["before"])==normal(t["after"]) and t["sink_loss"][0][1:]==[t["front"],t["options_before"]]
          and any(at>back and pair==[0,0] for at,pair in t["levels"]),"stock sink pulse")
    schedule={18:["in1","out1","out2","in2","sync1","sync2","spk1"],
              19:["spk3","cec1","cec2"],20:["arc3"],21:["arc2"]}
    results=[]
    for number,tags in schedule.items():
        owner=verified_owner(number,base)
        trials=[live(tag,owner) for tag in tags]
        check(len({x["instance"] for x in trials})==1,"module reloaded")
        for tag in tags:
            t=get("fed-opt-"+tag)["tv"]
            if tag.startswith("arc"):native_return(t,base)
            else:check(normal(t["before"])==normal(t["after"]),"route after "+tag)
        results.extend(trials)
    check(len(results)==2*len(CASES),"test count")
    return dict(controls=len(CASES),extra_earc_control=True,trials=results,final=final_checks(base))

if __name__=="__main__":print(json.dumps(verify()))
