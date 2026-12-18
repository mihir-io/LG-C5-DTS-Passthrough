"""Opt-in eARC return test for the two measured Onn EDIDs on HDMI 1.

The PCM evidence is a condition of this particular interrupted DTS-HD test.
It does not configure output formats. Future DTS core playback on standard
ARC or Optical needs its own routing, sink and encoded-output assertions.
"""
from plex_resident import prepare,checked,source,once,BASE,LINK,TRIAL_LINK,SNAP,OUT,check,MA_FILES
from vlc_dts import run
import sys
AUTO="c00ac16d3d21bf8545465ce49bff5ef7497dd9e396cb97f43289592691a3de45"
OPT="211783b42ab2baeeaab1bb4d89cc266a08ee0ccb96b95c08ac3238eb2c74fa66"

def monitor():
    guard=source("renew_guard_tv.py")
    guard=guard.replace("HDMI 3","HDMI 1").replace('=="3"','=="1"').replace("edid_digest(3)","edid_digest(1)")
    guard=guard.replace("FED_ORIG","STOCK_LINK")
    guard=once(guard,'row[3] in ("HDMI_PORT1","HDMI_PORT3")','row[3]=="HDMI_PORT3"')
    guard=once(guard,'(row[3]=="HDMI_PORT1" or row[4]=="0") and ','')
    guard=once(guard,'row[2] in ("0","48000")','row[2]=="768000"')
    guard=once(guard,'h["SamplingRate"] in ("0","48000")',
        'h["SamplingRate"] in ("0","768000")')
    return '\nOPT_DIGEST=%r\nAUTO_DIGEST=%r\n'%(OPT,AUTO)+guard+"\n"+source("plex_retry_tv.py")

def prepared():
    data,ref=prepare()
    check(checked(data)=="5d52ba6defcb9c904b33c60db17fe6e0a1527a438e549da1d3ae658e6e4969ae","initial owner")
    s=data.decode("ascii")
    s=once(s,"def resident_classify(",monitor()+"\ndef resident_classify(")
    for msg in ("encoded audio with eARC off","encoded audio before ARC return"):
        s=once(s,',"'+msg+'")',' or core_input_only(state,row,menu,front,now),"'+msg+'")')
    s=once(s,'    row=trip_route(st,data,row,changed)\n    st[','    row=checked_route(st,data,row,changed)\n    st[')
    s=once(s,' and st.get("verified_opt") and row[8:10]==["Off","1"]:', ' and st.get("verified_opt") and block==OPT_DIGEST and row[8:10]==["Off","1"]:')
    s=once(s,'elif menu==["external_arc","auto","on"] and row','elif menu==["external_arc","auto","on"] and block==AUTO_DIGEST and row')
    s=once(s,'            require(now-w["start"]<16000000',
           '            skip=retry_evidence(w,now,v,self.baseline)\n'
           '            charge=[v[0]-skip]+v[1:]\n'
           '            require(now-w["start"]<16000000')
    s=once(s,'zip(v,self.baseline,(3,12,9,0))','zip(charge,self.baseline,(3,12,9,0))')
    s=once(s,'            if not normal and self.baseline is None:',
        '            if normal:self.last_good=row[0]\n'
        '            if not normal and self.baseline is None:')
    s=once(s,'self.windows.append(dict(start=t,','self.windows.append(dict(prior=self.last_good,start=t,')
    s=once(s,'    if "query" in st or "opt_at" in st or "recover" in st:return .12',
        '    if "query" in st or "opt_at" in st or "recover" in st or (st.get("phase") or [""])[0]=="DTS-HD":return .12')
    check(s.count("service_update(")==4 and s.count("service_update(1,")==3 and
          all(k not in s for k in ("service_update(3,",'"restart"','"launch"',"setSystemSettings")) and
          s.count("setConfigs")==1 and source("core_session.py") in s and source("resident_port_tv.py") in s and
          s.split("vlc_trial(VideoSession(")[1]==data.decode().split("vlc_trial(VideoSession(")[1] and
          all(checked(p.read_bytes())==pin for p,pin in MA_FILES.values()),"limiting scope")
    compile(s,"<HDMI1 retry observer>","exec")
    return dict(onn=BASE,input=LINK,session=checked(s.encode("ascii")),before=ref["profile"],snapshot=SNAP),s.encode("ascii")

if __name__=="__main__":run(*sys.argv[1:],provider=prepared)
