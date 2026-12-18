"""Check saved C5 evidence and the diagnostic report filter with stdlib only.
This program has no TV connection. The sample reports below are synthetic.
"""
import json
from hashlib import sha256
from pathlib import Path
import socket
from pcm_observe import BUILD,PCM,require,observed
from pcm_window import compare
from card_return import core_observation,revoke_and_check
import card_session

DIR=Path(__file__).resolve().parent
NATIVE="6fe049d0a2593858e7dd42f3331da4c5f251247f7a74636d9516adcb4ad3ef96"
def load(name):
    return json.loads((DIR/name).read_text(encoding="ascii"))

def digest(name):
    return sha256((DIR/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()

def results_check(data):
    for name,d in data["sha256_lf"].items():
        require(digest(name)==d,name+" changed")
    orig=load("dts-guard-results.json")
    d,comp=data["target"],data["comparison"]
    require(d["kernel"]==orig["target"]["image_sha256"]==comp["kernel"] and
        d["revision"]==comp["revision"] and comp["pass_lines"]==116 and
        comp["result"]=="RESULT: all checks passed" and comp["removed"],"kernel comparison")
    require(d["digest"]==card_session.AUDIO_SHA and d["upstream_script"]==card_session.CLI_SHA
            and d["audit_exit"]==-125 and d["audit_direct_imports"]==["mutex_lock","mutex_unlock","printk"]
            and d["imports"]==17 and d["audit_branches_checked"]==452
            and d["callback_pairs"]==3 and d["status"]==["pcm","ac3","eac3","aac","mat","???"],"module")
    a,st,dec,r=[data[k] for k in ("capture","stock","decoder","rehearsal")]
    require(a["build"]==st["build"]==dec["build"]==r["build"]==BUILD and
            st["audio_extensions_absent"] and st["release"]==d["release"] and
            len(st["driver_labels"])==14 and set(st["driver_labels"].values())=={1} and
            len(st["stock"])==8 and any(m["sha256"]==d["stock_module"] for m in st["stock"]),"C5 stock")
    for m in st["stock"]:
        require(m["vermagic"]==d["vermagic"] and m["entries"]==d["entry"] and m["size"]==896,"stock ABI")
    meta=data["reader"]
    require(a["digest"]==meta["sha256"]==NATIVE==card_session.CARD_SHA and
            meta["callbacks"]==["card_mute",None,"card_route",None,"card_stop",None,"card_query",None,None]
            and not a["exit"] and not a["err"] and a["agrees"] and a["stable"] and a["removed"],"reader")
    require(all(data["sha256_lf"][k]==v for k,v in meta["files"].items()),"reader source")
    require(dec["ids"][0]=="decoder-uid=<unknown_type>" and "values=22," in dec["header"][1]
            and dec["values"]["Connect"]=="HDMI_PORT3" and dec["values"]["CurCodec"]=="PCM","decoder")
    require(r["baseline_back"] and not r["errors"] and r["removed"] and not r["audit_attempted"]
            and not r["audit_requested"] and "audit" not in r and not r["ready_for_dts"] and
            r["taint_before"]==r["taint_after"] and len(r["after"])==3 and
            r["fresh_utc"]>=r["read_utc"],"rehearsal")
    base=a["before"]
    require(base["pcm"]==PCM and observed(base)==(0,0,0) and base["underflow"]==19,"baseline")
    for row in (a["after"],dec["before"],dec["after"],st["before"],st["after"],r["baseline"],
                *r["after"],r["fresh"]):
        compare(base,row,0)
    usec=[]
    require(a["stock"]["81"]==base["mixer"] and a["stock"]["92"]==PCM,"PCM route")
    for native in (a["native"],r["native_before"],r["native_after"]):
        require(all(native[k]==v for k,v in a["stock"].items()) and native["input"]==[0,0,1,0,1,0]
            and native["gain"]==[0,0] and native["controller"]==0 and len(native["usec"])==12
            and native["code"]==0 and native["cause"]==1,"native observations")
        usec.extend(native["usec"])
    require(min(usec)>0 and max(usec)<20000,"read costs")
    return len(usec),min(usec),max(usec)

def check_rejection(func,*args):
    try:func(*args)
    except ValueError:return
    raise ValueError("expected rejection")

def filters():
    # No kernel output came from the TV. Test just the report parser.
    card_session.require=require
    import re
    card_session.re=re
    fixtures=[
      "decoded LG layout; example","initial eARC nonpcm=0 rate=48000 channels=2 acmod=0 mode=7 CS0=0 CS2=0",
      "clock3 ready=1 enabled=1 arc-callback=0 result=0 rate=48000 channels=0 flag=0",
      "output3 type=3 codec=0 channels=2 rate=48000 acmod=0 flag=1 on=1 edge=1 source=data port=0",
      "hdmi gate stock(returns 0) addr=test","hdmi set_output=test",
      "hdmi adec table=test stride=96 codec=+20 open=+8 started=+10",
      "hdmi adec1 codec@test=1 open@test=1 started@test=1",
      "hdmi cb_output_status=test shape=1 (compare) hd-compare=test bound=4 hd-supported=test",
      "hdmi cb name-load=test table=test entries=6","hdmi break walk complete nodes=0",
      "audit complete; unloading"]
    match=card_session.diagnostic_result
    require(match([],fixtures)["adec1"]==[1,1,1],"fixture")
    for bad in (fixtures[:-1],fixtures*2,["refused"]+fixtures,
                [s.replace("nonpcm=0","nonpcm=1") for s in fixtures],
                [s.replace("type=3","type=4") for s in fixtures],
                [s.replace("bound=4","bound=7") for s in fixtures],
                [s.replace("result=0","result=-19") for s in fixtures],
                [s.replace("edge=1","edge=0") for s in fixtures],
                [s.replace("rate=48000","rate=96000") for s in fixtures],
                [s.replace("started@test=1","started@test=0") for s in fixtures]):
        check_rejection(match,[],bad)
    check_rejection(match,fixtures,fixtures)
    check_rejection(match,["missing"],fixtures)
    stats=dict(mode=7,selftest_passed=1,gate_open=1,probe_registered=1,hd_probes_registered=2,
        input_probes_registered=2,mute_registered=1,mute_fixes=0,format_changes=0,
        app_route=0,app_overrides=0,hd_name_fixes=0,input_starts=1,input_properties=1,overrides=1,
        calls_matched=1,hd_status_accepts=1)
    signals=["HDMI start enabled for decoder 1","pass match index=1 codec-arg=0 bypass-arg=0 adec1-codec=48",
        "hd status codec=5 output-type=3 matched=1 adec0-codec=0 started=0 adec1-codec=48 started=1 decoder=1: accepted"]
    def recognized(s,c):
        return core_observation([],s,c)=="core event reported"
    require(recognized(signals,stats),"event parser")
    for a,b in (("codec=5 ","codec=7 "),("decoder=1","decoder=0"),("matched=1","matched=-1"),
                ("adec1-codec=48","adec1-codec=51"),("output-type=3","output-type=4")):
        require(not recognized([s.replace(a,b) for s in signals],stats),"wrong decoder or format")
    for k in ("mute_fixes","format_changes","app_route","hd_status_accepts"):
        require(not recognized(signals,{**stats,k:stats[k]+1}),"counter change")
    require(not recognized(signals[:-1],stats),"counter without event")
    for absent in (True,False):
        tx,rx=socket.socketpair()
        with tx,rx:
            rx.settimeout(.5)
            def absent_check():
                require(rx.recv(1)==b"","peer open during driver check")
                return absent
            def attempt():
                return revoke_and_check(tx,{"mixer":[0]*14},lambda:42,absent_check,lambda *args:None)
            if absent:require(attempt()==42,"readback")
            else:check_rejection(attempt)

def saved():
    return results_check(load("card-live.json"))
if __name__=="__main__":
    filters()
    print("Report filters and source cutoff passed. Saved read count, min and max microseconds",saved())
    print("PCM rehearsal only. No kernel module loaded. No live DTS result.")
