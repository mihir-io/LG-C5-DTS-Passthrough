"""Guarded HDMI 1 session for the Onn, with the same return checks as HDMI 3."""
import sys,json,re
from resident_port import build, BASE,LINK,TRIAL_LINK,MA_FILES,checked,OUT,source,check
from renew_resident import scoped_audit,with_sampler,once
from vlc_dts import run

SNAP="plex-pre"

def prepare():
    b,ref=build(SNAP,True,True,True)
    s=scoped_audit(b)
    route=source("fedora_watch_tv.py")
    route="def active_row(row):return row\n\n"+route[route.index("def trip_route("):]
    route=once(route,'port=="3"','port=="1"')
    # Keep the HDMI 1 classifier strict. There is no exception for encoded
    # audio with eARC off. Observe the counter even when Plex has no track.
    route=once(route,'    if st["menu"][0]=="external_optical":',
        '    require(statnum("hd_status_accepts")==st["opt_count"],"accept outside eARC")\n'
        '    if st["menu"][0]=="external_optical":')
    rule=source("renew_edid_tv.py")
    rule=rule.replace("HDMI 3","HDMI 1").replace(".hdmi3", ".hdmi1").replace('port=="3"','port=="1"')
    rule=rule.replace('port!="3"','port!="1"').replace("edid_digest(3)","edid_digest(1)").replace("service_update(3,","service_update(1,")
    rule=once(rule,'GATED["ports"][:2]+[FED_ORIG]+GATED["ports"][3:]','[FED_ORIG]+GATED["ports"][1:]')
    # The HDMI 1 CTA block differs from HDMI 3. Record the exact away digest
    # only while on a confirmed detour. Never replay those bytes. The only
    # writable condition remains the pinned full stock EDID and route.
    rule=once(rule,'        if menu[0]=="external_optical" and block==OPT_DIGEST and st.get("verified_opt"):',
        '        if block in (FED_ORIG,FED_TRIAL) or edid_digest(1)!=block:return\n'
        '        if menu[0]=="external_optical" and st.get("verified_opt") and row[8:10]==["Off","1"]:')
    rule=once(rule,' and block==AUTO_DIGEST:', ' and row[8:10]==["On","0"]:')
    rule=once(rule,'dict(armed=tick,mode=mode)','dict(armed=tick,mode=mode,away=block)')
    rule=once(rule,'expected=OPT_DIGEST if job["mode"]=="optical" else AUTO_DIGEST','expected=job["away"]')
    rule=rule.replace("FED_ORIG","STOCK_LINK").replace("FED_TRIAL","DTS_LINK")
    s=once(s,"def resident_classify(",route+"\n"+source("renew_outputs_tv.py")+"\n"+rule+"\ndef resident_classify(")
    s=once(s,'    menu_sample(st,data,row,changed)\n    st["keys"]','    row=trip_route(st,data,row,changed)\n    st["keys"]')
    s=once(s,'    if "query" in st:return .12','    if "query" in st or "opt_at" in st or "recover" in st:return .12')
    check("DIGEST" not in rule and '"3"' not in rule and 'edid_digest(3)' not in rule and
        source("resident_port_tv.py") in s and "core_input_only" not in s, "HDMI 1 scope")
    return with_sampler(b,s,ref,1)

def prepared():
    data,ref=prepare()
    check(all(checked(p.read_bytes())==pin for p,pin in MA_FILES.values()),"Onn helper")
    return dict(onn=BASE,input=LINK,session=checked(data),before=ref["profile"],snapshot=SNAP),data

def session(tag):
    check(re.fullmatch("eim-[0-9]{2}",tag),"session")
    path=OUT/("dts-"+tag+".active")
    check(path.exists() and not any(path.with_suffix(s).exists() for s in (".stop",".fault",".json")),"session ended")
    r=json.loads(path.read_text())
    if r["session"]!=prepared()[0]["session"]:
        from plex_retry import prepared as on_retry
        check(r["session"]==on_retry()[0]["session"],"wrong owner")
    check(r["profile"]==TRIAL_LINK,"wrong port")
    return r

if __name__=="__main__":run(*sys.argv[1:],provider=prepared)
