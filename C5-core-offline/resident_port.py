"""Build a resident session with the pinned driver and a per-input profile owner."""
from advert_read import OUT as LOG,READ,check,source,json
from advert_sim import expected,sha,NEW,OLD
from core_peer import checked,LINK,BASE
from live_core import TRIAL_LINK
from vlc_package import bundle,OUT,inspect,loop_assets,MA_FILES
import re,sys

def load_reference(tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"snapshot tag")
    ref=json.loads((LOG/(tag+".json")).read_text())
    initial=json.loads((LOG/"hdmi1.json").read_text())
    a,b=expected(ref,1)
    check(sha(a)==LINK and sha(b)==TRIAL_LINK and
        all(ref[k]==initial[k] for k in ("menu","front","profile","cache","absent","ports"))
        and ref["absent"] and ref["link"][:2]==["1","1"] and
        ref["row"][1:12]==initial["row"][1:12],"C5 stock route")
    return ref

def model_ref(ref):
    probe=json.loads((LOG/"model1.json").read_text())
    check(not probe["errors"] and probe["model_restored"] and probe["alarm"]==0 and
        ref["profile"]==probe["before"]["profile"]==probe["after"]["profile"],"model rehearsal")
    m=probe["samples"][-1]
    check(m["config"]=="TrueHD+dts" and m["ports"][:3]==ref["profile"]["ports"][:3] and
         m["ports"][3]=="35c6115a788519e03fdf75be691c61638800605c57d6c100d938b5085bf36427" and
         m["templates"]==ref["profile"]["templates"],"model effects")
    profile={k:m[k] for k in ref["profile"]}
    profile["ports"]=list(profile["ports"])
    profile["ports"][0]=TRIAL_LINK
    return profile

def build(tag,model=False,track_return=False,async_menu=False):
    ref=load_reference(tag)
    keep={k:ref[k] for k in ("profile","services","menu","cache")}
    legacy=bundle(True,True,True,True,True)
    check(checked(legacy)=="e1435ff26f19f019fa35cc4ec0b22c1e4eeaea8097a601c0139a8457baa7fb37","resident package changed")
    original=legacy.decode("ascii")
    old=source("core_profile.py").split("def notify(")[0]
    audio=source("advert_window_tv.py").split("def observe_for(")[0]
    prelude=READ.split("def snapshot_hdmi()")[0]+audio
    extra=""
    if model:
        from resident_model import support
        extra=support()+"\nGATED="+repr(model_ref(ref))+"\n"
    replacement=prelude+"\nPORT=1\nREF="+repr(keep)+"\n"+extra+source("resident_port_tv.py")
    check(original.count(old)==1 and original.count("profile_snapshot(TRIAL)==temporary")==1,"expected owner")
    payload=original.replace(old,replacement).replace("profile_snapshot(TRIAL)==temporary","current_route(DTS_LINK)==temporary")
    if track_return:
        # The 6 s close window used to expire while the user was on another input.
        # Retain the existing transition interval through the actual return.
        trigger='def resident_poll(st,now):\n'
        check(model and payload.count(trigger)==1,"monitor layout")
        payload=payload.replace(trigger,trigger+
            '    if st.get("selected") in ("2","3") or st.get("previous_start")=="0":\n'
            '        st["watch_close"]=now+6500000\n')
        check(source("core_session.py") in payload and source("vlc_repeat_tv.py") in payload,
              "changed driver owner or transition thresholds")
    if async_menu:
        start=payload.index("    # Always re-query on signal")
        stop=payload.index('    st["keys"]=key',start)
        payload=payload[:start]+'    menu_sample(st,data,row,changed)\n'+payload[stop:]
        payload=payload.replace(trigger,source("resident_menu_tv.py")+'\n'+trigger+
            '    if "query" in st:return .12\n')
        check(track_return and source("core_session.py") in payload and source("vlc_repeat_tv.py") in payload
              and payload.count("def menu_query(")==1,"input observer layout")
    code="\n".join(line for line in payload.splitlines() if not line.lstrip().startswith("#"))
    check(code.count("systemctl")==2 and '["/bin/systemctl","is-active"]' in code and
        '["/bin/systemctl","show"' in code and
        code.count("setConfigs")==int(model) and
        all(x not in code for x in ("restart","apply_audio(","setSystemSettings",'"launch"',
        "amixer","/proc/aaudio","/dev/snd","profile_snapshot(TRIAL)")) and
        all(payload.count(x)==1 for x in ("def profile_owner(","def repeat_listen(","driver.enter(",
             "driver.finish(","repeat_release(request,lifetime,True)","repeat_release(rd,54,False)",
             '["/sbin/rmmod","earc_route"]',"service_update(1,BLOCKS[TRIAL],True)",
             "service_update(1,BLOCKS[ORIGINAL],True)")),"profile and lifecycle scope")
    compile(payload,"<C5 resident input>","exec")
    return payload.encode("ascii"),ref

def plan(tag,policy="input"):
    check(policy in ("input","guarded","guarded-return","guarded-menu"),"mode")
    inspect()
    loop_assets()
    data,ref=build(tag,policy!="input",policy in ("guarded-return","guarded-menu"),policy=="guarded-menu")
    check(all(checked(path.read_bytes())==pin for path,pin in MA_FILES.values()),"source helper")
    r=dict(onn=BASE,input=LINK,session=checked(data),before=ref["profile"],snapshot=tag,policy=policy)
    (LOG/"resident-plan.json").write_text(json.dumps(r,indent=2))
    print("Checked original driver, Onn helper, DTS core cue, EIM scope and trial digest",checked(data))

def prepared():
    r=json.loads((LOG/"resident-plan.json").read_text())
    policy=r.get("policy","input")
    data,ref=build(r["snapshot"],policy!="input",policy in ("guarded-return","guarded-menu"),policy=="guarded-menu")
    check(checked(data)==r["session"] and r["before"]==ref["profile"],"run plan changed")
    return r,data

if __name__=="__main__":plan(*sys.argv[1:])
