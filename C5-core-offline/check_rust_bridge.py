"""Exercise the production eARC IPC adapter on the builder with the ARM image.
Use the captured fast status timestamps and emitted audio callbacks. No LG writes.
"""
import json
from rust_replay import earc
from rust_host import file,verified,pin
from rust_build import remote,TARGET

HARNESS=r'''
import time
from types import SimpleNamespace
ROW=["", "", "", "HDMI_PORT1", "1", "UNKNOWN", "2", "0", "On", "0"]
JOIN_CANARY=["external_arc","passThrough","on"]
def require(v,msg):
    if not v:raise ValueError(msg)
def values(k):
    return dict(Codec=fmt,SamplingRate=rate,HDMIConnected="1",AudioData="1",N=nc[0],CTS=nc[1])
def read_state():return ROW
def active_row(row):return row
def edid_digest(p):return block
def cable_levels():return (1,1)
def statnum(k):return count+1
def rs_id():return owner
def rs_start(mode):
    return subprocess.Popen(["qemu-arm",ARM,mode],stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
def CLOCK():return origin+(time.monotonic_ns()//1000-start)
def wait(t):
    time.sleep(max(0,(t-CLOCK())/1e6))
for trace in TRACES:
    a=trace[0]
    owner=a["owner"]
    window=a["window"]
    count=window["count"]
    x=trace[-1]
    fmt=x["codec"]
    rate="48000" if fmt=="DTS" else "192000"
    ROW[1:3]=[fmt,rate]
    first=next(r["route"] for r in trace if "route" in r)
    block=first["profile"]
    nc=first["clock"][2:]
    origin=a["at"]-220000
    start=time.monotonic_ns()//1000
    out={}
    native=Native(out)
    gap={"mode":"earc","return_at":window["back"]}
    w=gap["timing_window"]={"arm":[window["sample"],window["armed"],window["back"],count,owner]}
    try:
        native.send(owner,"open",["opened"],mode="earc",window=origin)
        wait(a["at"])
        # Repeat the arm update that the first live toggle exposed.
        w["arm"][:2]=[window["sample"]-1750000,window["armed"]-1750000]
        rs_early(gap)
        w["arm"][:2]=[window["sample"],window["armed"]]
        rs_early(gap)
        assert sum(op=="arm" for _,op,_ in out["rust"]["events"])==2
        for q in trace[1:]:
            wait(q["at"])
            if q["op"]=="candidate":
                if "candidate" not in w:
                    w.update(candidate=q["at"],clock_pair=nc,clocked=[fmt,rate],initial_ports=[0,None,["1","1","0"],[q["route"]["hardware"]]])
                if q["route"]["hardware"]=="On":w["hardware_on"]=q["at"]
                rs_early(gap)
                assert not native.renew
            elif q["op"]=="confirm":rs_early(gap,True)
            elif q["op"]=="proof":rs_output(gap,ROW,values("hdmi"),q["log"])
        native.send(owner,"close",["release"])
    finally:native.finish()
    assert out["rust"]["exit"]==0
    print(owner,fmt,[a[2]["action"] for a in out["rust"]["events"]])
'''

def readback_tests():
    """Use the generated adapter, a fixed clock and two measured sample pairs."""
    import ast
    from threading import Lock
    from types import SimpleNamespace
    from rust_earc import prepared
    source=ast.parse(prepared()[0].decode("ascii"))
    names={"arm_earc_readback","arc_path","stock_readback"}
    functions=[f for f in source.body if isinstance(f,ast.FunctionDef) and f.name in names]
    assert len(functions)==len(names)
    sampler=SimpleNamespace(lock=Lock(),baseline=[0,0,0,1],windows=[{}])
    status=iter([])
    def controls():
        value=next(status)
        if isinstance(value,Exception):raise value
        return value
    waits=[]
    env=dict(NORMAL="normal",FED_TRIAL="trial",OPTION_EDID={"earc":{"small"}},
        CLOCK=lambda:now,edid_digest=lambda p:"trial",sampler=sampler,
        output_ports=lambda:[0,["0","0","0","1"],["1","1","0","PCM"],["Off"]],
        luna_audio=lambda k:{"arcActivation":"eARC"},statnum=lambda k:1,
        controls=controls,time=SimpleNamespace(sleep=waits.append))
    exec(compile(ast.Module(body=functions,type_ignores=[]),"<readback tests>","exec"),env)
    # auto41 crossed the lower bound, auto40 was entirely inside the window.
    for sample,now,back,accept in ((4723551818,4723657495,4722207104,False),
                                   (4598733024,4598836587,4593694649,True),
                                   (1400001,1550000,1,False),(1400002,1550000,1,True),
                                   (7850000,7950000,1,False)):
        sampler.windows=[{}]
        gap=dict(mode="earc",earc_off=True,reduced="small",return_at=back,count=1)
        env["arm_earc_readback"]({"identity":7},gap,"normal",(1,1),[0]*8+["Off","0"],sample)
        assert ("timing_window" in gap)==accept
        if accept:assert gap["timing_window"]["arm"]==[sample,now,back,1,7]
    status=iter([ValueError("receiver"),"ready"])
    assert env["stock_readback"]()=="ready" and waits==[.45]
    for message,retries in (("receiver",2),("receiver capability",0),("profile",0)):
        waits.clear()
        status=iter([ValueError(message)]*(retries+1)+["unexpected"])
        try:env["stock_readback"]()
        except ValueError as e:assert str(e)==message and waits==[.45]*retries
        else:raise AssertionError("invalid stock status accepted")
    print("5 eARC timing checks and 4 stock readback checks passed")

def run():
    readback_tests()
    b,_=verified()
    target="target/"+TARGET+"/release/c5-supervisor"
    assert remote("sha256sum "+target).decode().split()[0]==pin(b)
    traces=[]
    for n,tag in enumerate(("ma05","ma2","core05","core2"),33):
        seq=earc(tag,n)
        trace=[r for r in seq if r["op"] in ("arm","candidate","confirm","proof")]
        if len(trace)==2:
            trace.insert(1,next(r for r in seq if trace[0]["at"]<r["at"]<=trace[-1]["at"] and
                r["op"]=="route" and r["route"]["accepts"]==trace[0]["window"]["count"]+1))
        traces.append(trace)
    program=file("rust_wire.py")+"\n"+file("rust_earc_tv.py")+"\nRS_PIN=%r\nARM=%r\nTRACES=%r\n"%(pin(b),target,traces)+HARNESS
    print(remote("python3 -B -",program.encode("ascii"),45).decode())
if __name__=="__main__":run()
