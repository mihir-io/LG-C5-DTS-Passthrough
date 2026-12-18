"""Check the display experiments using saved evidence only."""
from display_owner import profiles,assemble_display,playback,with_audio
from display_probe import video_observer,MODES
from pc_probe import pc_observer
from verify_fedora import get,nhk,check,BASE,LINK,TRIAL,STOCK,profile,read,CUE,FILES,SINK,EMPTY
from verify_join import session
from verify_renew import time_of
from fedora_probe import checked,program
from advert_sim import sha
import json

CONTROLS={"pc":"pc0","game":"game000","deep":"deep0"}
def compare(x,y):
    # Input records have no defined order. webOS rewrites the file when the
    # video settings change, so check its content hash and keep both times.
    for v in (x,y):
        v["edid"]["data"].sort(key=lambda d:d["inputPort"])
    check(x.keys()==y.keys() and x["cache"][0]==y["cache"][0],"cache hash")
    check(all(x[k]==y[k] for k in x if k!="cache"),"control state")
def test(tag,codec):
    r=get("fed-disp-"+tag)
    t=r["tv"]
    mode=t["path"]
    pc=mode=="pc"
    pcm=codec=="PCM"
    base=get("display-pre")
    check(r["code"]==checked(pc_observer(codec) if pc else video_observer(mode,codec)) and
          r["source"]==checked(program(codec) if pcm else playback(codec,mode)),"program "+tag)
    check(tag.startswith(mode) and t["codec"]==codec and not r["errors"] and not r["exit"] and
          not t["errors"] and t["guard"]==t["menu_owner"]==0 and t["front"]=="com.webos.app.hdmi3","trial "+tag)
    nhk(r["nhk"])
    check(t["restored"][1:12]==base["row"][1:12] and t["after"]["front"]==base["front"] and
          all(t["after"][k]==base[k] for k in ("services","menu")) and t["before"]["cache"][0]==base["cache"][0]
          and all(t["before"][k]==v for k,v in (base["profile"] if pcm else profile(base)).items()),"baseline "+tag)
    compare(t["before"],t["after"])
    a=t["display_before"]
    check(a==t["display_after"] and a["port"]==a["current"]=={"gameOptimization":"on","uhdDeepColor":"4k"}
          and a["scope"]=={"gameInput":"hdmi3"} and not a["pc"]["hdmi3"] and not a["icon"]["modified"]
          and a["sound"]["inputAudioFormatHDMI3"]=="bitstream" and a["picture"]["pictureMode"]=="game","display "+tag)
    ev={key:(ts,v) for ts,key,v in t["events"]}
    start=ev["request"][0]
    end=ev["return_reply"][0]
    mid=ev["target"][1]
    normal,target=(False,True) if pc else MODES[mode][1:3]
    check(ev["request"][1]==ev["held"][1]==target and ev["return"][1]==ev["restored"][1]==normal and
          ev["reply"][1] and ev["return_reply"][1] and start<ev["target"][0]<ev["held"][0]<end and
          end<ev["restored"][0]<t["return"] and mid["icon"]==a["icon"] and mid["sound"]==a["sound"],"transition "+tag)
    initial=STOCK if pcm else TRIAL
    check(t["signal"][0][3]==t["signal"][-1][3]==initial and
          all(s[1]==t["instance"] for s in t["signal"]) and bool(t["instance"])!=pcm,"identity "+tag)
    check(all(s[8:10]==["On","0"] for s in t["rows"] if start<s[0]<t["return"]),"eARC route "+tag)
    block=sha(bytes.fromhex(ev["away_bytes"][1]))
    if pc:
        check(block==initial and mid["pc"]==dict(a["pc"],hdmi3=True) and ev["picture"][1]["pc"]==mid["pc"] and
              all(s[3]==initial for s in t["signal"]),"PC profile")
        for name,flag,lo,hi,count in (("tv","0",start-3300000,start,2),("pc","1",start+1600000,end,5),
                                    ("tv","0",end+1100000,t["return"],3)):
            readings=[s for ts,p,q in t["pc_status"] if lo<ts<hi and "rgb444="+flag in q
                       for s in p if "curr_input:hdmi_"+name+"," in s]
            check(len(readings)>=count,"PC readback "+tag)
    else:
        alt,old,new=profiles()[mode]
        check(mid["pc"]==a["pc"] and (mid["port"]["gameOptimization"],mid["port"]["uhdDeepColor"])==alt
              and block in (old,new) and any(start<z[0]<end and z[3]==block for z in t["signal"]),
              "alternate mode "+tag)
        check(any(start<ts<end and "link_video_width:3840" in p and b[2]==block
                  for ts,p,o,b in t["display_link"]),"alternate video "+tag)
    check(all(k in t["display_link"][-1][1] for k in ("link_hpd:1","link_video_width:3840","link_video_height:2160")),
          "picture restore "+tag)
    return r,t,start,end,block

def players(r,codec,digests):
    hd=codec=="DTS_HD"
    hz="192000" if hd else "48000"
    channels="8" if hd else "2"
    fed=r["fed"]
    v=fed["events"]
    heads=[i for i,(k,x) in enumerate(v) if k=="ready"]
    tails=[i for i,(k,x) in enumerate(v) if k=="done"]
    check(not fed["exit"] and not fed["stderr"] and len(heads)==len(tails)==len(digests) and
          heads[0]==0 and tails[-1]==len(v)-1,"source session count")
    for i,(a,z,want) in enumerate(zip(heads,tails,digests)):
        fmt,pid,spec,aes,digest,pin=v[a][1]
        check(fmt==codec and pid>0 and digest==want and pin==FILES[codec][2] and "channels: "+channels in spec
              and "format: S16_LE" in spec and any(x.startswith("rate: "+hz+" ") for x in spec)
              and aes==[6,130,0,14 if hd else 2],"source type")
        rows=[x for k,x in v[a:z] if k=="sample"]
        final=i==len(heads)-1
        valid=rows if final else rows[:-1]
        check(len(valid)>2 and all(x[1] and x[2]==want for x in valid)
              and valid[-1][3]>valid[0][3],"source progression")
        if not final:
            check(rows[-1][2]!=want and rows[-1][2] in (EMPTY,STOCK,*digests) and
                  any(k=="edid" and x[1]==digests[i+1] for k,x in v[z+1:heads[i+1]]),"Fedora reconnect")
        d=v[z][1]
        check(d[0]==0 and d[1]>0 and d[2:]==[[4,130,0,2],"closed",SINK,""],"Fedora close")

def audio(tag,codec,owner=None):
    r,t,a,z,digest=test(tag,codec)
    pc=t["path"]=="pc"
    hd=codec=="DTS_HD"
    rate,ch=("192000","8") if hd else ("48000","2")
    change=next(at for at,k,v in t["events"] if k=="return")
    ends=[t["return"]] if pc else [a,change,t["return"]]
    blocks=[TRIAL] if pc else [TRIAL,digest,TRIAL]
    if not pc:check(digest==profiles()[t["path"]][2],"DTS not advertised while off")
    players(r,codec,blocks)
    outputs=[time_of(l) for l in t["out"] if "eARC Output Format : 1," in l]
    check(len(outputs)==len(ends) and outputs[0]<a and (pc or a<outputs[1]<change<z<outputs[-1]),"outputs "+tag)
    initial=t["signal"][0][2]
    check(t["profile3"]==[TRIAL,t["instance"],initial+len(outputs)],"acceptance count")
    windows=[]
    for i,(ts,end,block) in enumerate(zip(outputs,ends,blocks)):
        check(any(time_of(l)==ts and l.endswith("eARC Output Format : 1, "+rate) for l in t["out"])
              and any(0<=time_of(l)-ts<12000 and "ARC ??? "+ch+" ch" in l and rate+" Hz" in l for l in t["out"])
              and not any("eARC Output Format : 0," in l and ts<time_of(l)<end for l in t["out"]),"callback or PCM interruption")
        late=ts+1250000
        rows=[s for s in t["rows"] if late<s[0]<end]
        clocks=[s for s in t["signal"] if late<s[0]<end]
        check(len(rows)>=8 and len({s[-1] for s in rows})==1 and
              all(s[1:5]==[codec,rate,"HDMI_PORT1","1"] and s[7:10]==["0","On","0"] for s in rows)
              and len(clocks)>=2 and all(s[2:7]==[initial+i+1,block,"eARC","1","1"] and
              min(map(int,s[7:9]))>0 and s[9:]==[codec,rate] for s in clocks),"unstable window "+tag+" "+str(i))
        windows.append([len(rows),len(clocks),round((rows[-1][0]-ts)/1e6,3)])
    if owner:
        events=[(ts,k,v) for ts,k,v in owner["core"]["resident"].get("edid_events",[]) if a<=ts<t["return"]]
        if pc:check(not events,"PC triggered repair")
        else:
            check([k for ts,k,v in events].count("alternate stream")==1 and
                  any(k=="rejoined" and z<ts<outputs[-1] and v[:2]==[t["path"],t["instance"]] for ts,k,v in events)
                  and all(ts>z for ts,k,v in events if k=="send"),"rejoin")
    return dict(tag=tag,identity=t["instance"],windows=windows,
                to_off=None if pc else round((outputs[1]-a)/1e6,3),
                to_on=None if pc else round((outputs[-1]-z)/1e6,3))

def cleanup():
    initial,final=[get("display-"+tag) for tag in ("pre","final")]
    for rec in (initial,final):rec["edid"]["data"].sort(key=lambda item:item["inputPort"])
    check(all(initial[k]==final[k] for k in ("profile","ports","edid","front","menu","services","absent"))
          and initial["cache"][0]==final["cache"][0] and final["absent"] and
          initial["row"][1:12]==final["row"][1:12] and final["link"][:2]==["1","1"] and
          min(map(int,final["link"][2:]))>0,"stock C5 state")
    a,b=[get("dispmenu-"+tag) for tag in ("original","final")]
    check(a["ports"]==b["ports"] and b["ports"]["3"]["settings"]=={"uhdDeepColor":"4k","gameOptimization":"on"}
          and b["ports"]["3"]["dimension"]=={"gameInput":"hdmi3"} and b["ports"]["3"]["returnValue"] and
          a["icon"]["devices"]["settings"]==b["icon"]["devices"]["settings"] and
          all(a[k]["values"]==b[k]["values"] for k in ("sound","other","picture")),"display restoration")
    check(not json.loads(b["other"]["values"]["hdmiPcMode"])["hdmi3"],"PC setting")
    for tag in ("pre","final"):
        f=get("fedora-display-"+tag)
        check(f["digest"]==STOCK and f["edid"]==initial["ports"][2],"Fedora stock EDID")
    check(get("dispscreen-pre")==get("dispscreen-final"),"Fedora display modes")
    n=read(CUE,"mat-nhk-stock-43")
    check(n["state"]==BASE and n["moving"] and n["onn"]["hdmi"]=="stock" and
          n["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK PCM")
    pair=[get("health-display-"+tag) for tag in ("end","stable")]
    for v in pair:
        check(v["services"]==initial["services"] and v["ram_clear"] and v["removed"] and
              not v["faults"] and v["row"][1:12]==initial["row"][1:12] and "NRestarts=0" in v["audiod.service"]
              and v["audiod.service"]==get("health-options-stable")["audiod.service"],"stock health")
    elapsed=(pair[1]["clock"]-pair[0]["clock"])/1e6
    check(elapsed>=20 and pair[0]["row"][-1]==pair[1]["row"][-1],"stock PCM stability")
    return dict(seconds=round(elapsed,3),settings=b["ports"]["3"]["settings"],pc=False,
                cache_content_restored=True,cache_timestamp_changed=initial["cache"][1]!=final["cache"][1])

def verify():
    base=get("display-pre")
    for tag in CONTROLS.values():test(tag,"PCM")
    for tag in ("game0","game00"):
        preflight=get("fed-disp-"+tag)
        check("tv" not in preflight and "KeyError: 'configs'" in preflight["errors"][0],"preflight history")
        nhk(preflight["nhk"])
    owner=session(22)
    c=owner["core"]
    check(owner["session"]==checked(assemble_display()[0]) and not c["errors"] and not owner["exit"]
          and not owner["errors"] and owner["profile"]["temporary"]==profile(base)
          and owner["base"]["before"]==owner["end"]["final"]==base["profile"] and owner["end"]["restored"]
          and owner["fed"]==STOCK and not c["optical_counters"],"owner state")
    nhk(owner["nhk"])
    observations=[audio(mode+k,codec,owner) for mode in CONTROLS for k,codec in (("1","DTS_HD"),("2","DTS"))]
    check(len({r["identity"] for r in observations})==1,"module reloaded")
    details=c["driver"]["counters"]
    count=sum(len(r["windows"]) for r in observations)
    check(details["hd_status_accepts"]==count and not details["app_overrides"],"driver count")
    actions=c["resident"]["edid_events"]
    check(not any(k in ("send","automatic return","detached") for ts,k,v in actions),"unexpected intervention")
    return dict(tests=observations,accepted=count,restored=cleanup())
if __name__=="__main__":print(json.dumps(verify()))
