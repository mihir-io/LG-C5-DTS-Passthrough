"""Stop-only connection from a future HDMI core trial to the existing Onn
peer and stock PCM supervisor. No permission to send audio or load a module.
Never block a source cut on kernel or DSP diagnostics.
"""
import re
import socket

def close_source(peer):
    # Sole owner of the established source socket. Never ask a second process
    # for permission, or wait for the HDMI state before delivering EOF.
    if peer is None:
        return
    try:
        peer.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    finally:
        peer.close()

def core_observation(previous,current,counters):
    """Correlate fresh LG module counters and scoped status, for diagnosis only.
    Never convert the aggregate hd_status_accepts into an Event 5 observation.
    The upstream code logs at most five accepted status messages.
    """
    if current[:len(previous)]!=previous:
        return "incomplete log"
    added=current[len(previous):]
    if any(re.search("unmuted|mute reapplied|failed|refused|unloaded|format changed",s,re.I)
           for s in added):
        return "unexpected driver change"
    if any(counters.get(k)!=v for k,v in {
        "mode":7,"selftest_passed":1,"gate_open":1,"probe_registered":1,"hd_probes_registered":2,
        "input_probes_registered":2,"mute_registered":1,"mute_fixes":0,"format_changes":0,
        "app_route":0,"app_overrides":0,"hd_name_fixes":0}.items()):
        return "driver scope unconfirmed"
    if not all(type(counters.get(k)) is int and 0<counters[k]<=0xffffffff for k in
               ("input_starts","input_properties","overrides","calls_matched","hd_status_accepts")):
        return "missing progress"
    if counters["input_starts"]!=1 or counters["overrides"]!=counters["calls_matched"]:
        return "ambiguous route"
    seen=matched=count=0
    for s in added:
        if s.startswith("HDMI start enabled"):
            if s!="HDMI start enabled for decoder 1":return "other decoder"
            seen+=1
        elif s.startswith("pass match"):
            if not re.fullmatch(r"pass match index=1 codec-arg=\d+ bypass-arg=\d+ adec1-codec=48",s):
                return "other route"
            matched+=1
        elif s.startswith("hd status"):
            if not re.fullmatch(r"hd status codec=5 output-type=3 matched=1 adec0-codec=\d+ "
                                r"started=0 adec1-codec=48 started=1 decoder=1: accepted",s):
                return "ambiguous status"
            if not seen or not matched:return "early status"
            count+=1
    if seen!=1 or matched!=counters["calls_matched"] or count!=counters["hd_status_accepts"]:
        return "incomplete progress"
    return "core event reported"

def read_counters():
    # Scalar module statistics only. No command or path arrives from the peer.
    names=("mode selftest_passed gate_open probe_registered hd_probes_registered "
           "input_probes_registered mute_registered mute_fixes format_changes "
           "app_route app_overrides hd_name_fixes input_starts input_properties "
           "overrides calls_matched hd_status_accepts").split()
    out={}
    for name in names:
        with open("/sys/module/earc_route/parameters/"+name,"rb") as f:
            data=f.read(32)
        if not re.fullmatch(rb"[0-9]{1,10}\n?",data) or int(data)>0xffffffff:
            raise ValueError("invalid counter")
        out[name]=int(data)
    return out

def revoke_and_check(peer,base,read_state,absent,compare_state):
    """First cut the source, then check for return of the original PCM owner.
    A missing sample or remaining extension cannot grant permission to restore.
    Used for the diagnostic with no peer and the original unmuted PCM baseline.
    """
    close_source(peer)
    if not absent():raise ValueError("driver still present")
    row=read_state()
    compare_state(base,row,base["mixer"][5])
    if not absent():raise ValueError("audio extension changed")
    return row
