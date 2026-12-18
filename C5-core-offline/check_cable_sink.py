"""Offline gate checks. No network or hardware access."""
from cable_resident import sink_prepare,source,check
from types import SimpleNamespace as S
import subprocess

def test():
    s=S(now=12000000,volts=1,accept=2,arc=["On","0"],cap=["dts"],port="3",notes=[])
    menu=["external_arc","passThrough","on"]
    d=dict(CLOCK=lambda:s.now,raw=lambda p:("link_hdmi_5v:%d"%s.volts).encode(),
           require=check,statnum=lambda k:s.accept,renew_note=lambda d,k,v:s.notes.append(k),
           read_state=lambda:[0]*8+s.arc,output_ports=lambda:[[],[],["1","1","0"]],
           menu_result=lambda:(s.now,menu,s.port),receiver=lambda:s.cap,GATED={"connected":["dts"]},
           edid_digest=lambda p:"read only",subprocess=subprocess)
    exec(source("cable_sink_tv.py"),d)
    t=dict(previous_detail={"hd_status_accepts":2},menu=menu,selected="3",trial_seen=s.now)
    def wait():return d["bridge_wait"](t,{},d["read_state"](),{"hd_status_accepts":s.accept})
    def reject():
        try:wait()
        except (RuntimeError,ValueError,AssertionError):return
        raise ValueError("accepted invalid state")
    check(not wait(),"normal")
    s.volts=0
    check(wait(),"physical loss")
    s.arc=["Off","1"]
    s.now+=80000000
    check(wait(),"time for physical return")
    s.accept=3
    reject()
    s.accept=2
    s.volts=1
    check(wait(),"power only")
    s.arc=["On","0"]
    check(wait(),"debounce")
    s.now+=2000000
    s.cap=["different"]
    reject()
    s.cap=["dts"]
    s.now+=2000000
    s.port="1"
    check(wait(),"wrong input")
    s.port="3"
    s.now+=2000000
    check(not wait() and s.notes==["sink lost","sink back"],"verified return")
    s.volts=0
    reject()
    print("Verified guarded loss, limited activity, receiver identity, delayed return and single use",len(sink_prepare()[0]))
if __name__=="__main__":test()
