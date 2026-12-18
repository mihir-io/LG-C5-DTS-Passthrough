"""Use one ARM artifact for offline replay, on-device replay and the live experiments."""
import base64, hashlib, json, zlib
from rust_build import OUT,binary,HERE

def file(name):
    return (HERE/name).read_text(encoding="ascii")

def pin(b):
    return hashlib.sha256(b).hexdigest()

def pack(b):
    return base64.b64encode(zlib.compress(b,9)).decode("ascii")

def verified():
    b=binary()
    report=json.loads((OUT/"replay.json").read_text())
    if report["binary"]!=pin(b) or not all(t["ok"] for t in report["tests"].values()):
        raise ValueError("recording validation required")
    return b,report

def payload(live=False):
    b,report=verified()
    if live:
        proof=json.loads((OUT/"device.json").read_text())
        faults=json.loads((OUT/"faults.json").read_text())
        if faults["binary"]!=pin(b) or len(faults["rejections"])<27:
            raise ValueError("fault validation required")
        if proof["binary"]!=pin(b) or proof["decisions"]!=report["decisions"] or not proof["live_ipc"]:
            raise ValueError("on-device validation required")
    return "\nRS_PIN=%r\nRS_DATA=%r\n"%(pin(b),pack(b))+file("rust_wire.py")+"\n"

def device_replay(pipe,pin_arg):
    from arc_live import ssh
    from rust_replay import inputs,recordings
    import subprocess
    b,report=verified()
    data=inputs(recordings())
    if pin(data)!=report["inputs"]:raise ValueError("fixtures changed")
    source=payload()+"\nRS_INPUT=%r\n"%pack(data)+r"""
import time
def CLOCK():return time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1000
p=rs_start("--replay")
try:
    data=zlib.decompress(base64.b64decode(RS_INPUT))
    result,_=p.communicate(data,timeout=30)
    if p.returncode:raise ValueError("replay exited")
finally:
    if p.poll() is None:p.kill();p.wait()
r={}
test=Native(r)
try:
    test.send(1,"open",["opened"],window=CLOCK(),mode="earc")
    test.send(1,"close",["release"])
finally:test.finish()
print(json.dumps(dict(binary=RS_PIN,decisions=hashlib.sha256(result).hexdigest(),
     live_ipc=r["rust"]["exit"]==0,calls=result.count(b"\n"))))
"""
    cp=subprocess.run(ssh(pipe,pin_arg),input=source.encode("ascii"),timeout=59,capture_output=True)
    if cp.returncode:
        raise ValueError(cp.stderr.decode(errors="replace")[-400:])
    r=json.loads(cp.stdout)
    print(r)
    if r["binary"]!=pin(b) or r["decisions"]!=report["decisions"] or not r["live_ipc"]:
        raise ValueError("on-device replay mismatch")
    (OUT/"device.json").write_text(json.dumps(r,indent=2))

def once(s,old,new):
    if s.count(old)!=1:raise ValueError(("controller version",old,s.count(old)))
    return s.replace(old,new)

def assemble(program,experiment):
    if experiment not in ("switch","speaker","auto","core"):raise ValueError("unsupported experiment")
    s=program.decode("ascii")
    def edit(a,b):
        nonlocal s
        s=once(s,a,b)
    s=payload(True)+s
    # Only the active controller should own the native command pipe. If
    # the controller exits, the return-to-HDMI-1 child must not mask EOF.
    edit("        os.close(wr)\n        try:\n            if select.select([rd], [], [], 40)",
         """        os.close(wr)
        if native is not None:
            os.close(native.p.stdin.fileno())
            os.close(native.p.stdout.fileno())
        try:
            if select.select([rd], [], [], 40)""")
    edit("    wait_stock()\n    r[\"restored\"]=True",'''    rs_stock_return(r)
    wait_stock()
    r["restored"]=True''')
    # The independent driver and profile cleanup processes retain their original
    # code. Start the decision process only in the active owner, after forking.
    edit("    guard = None\n    lease = None","    guard = None\n    lease = None\n    global native\n    native=None")
    edit('        require(owner>0,"missing audio owner")','''        require(owner>0,"missing audio owner")
        native=Native(r)
        native.send(owner,"open",["opened"],mode="arc",window=r["driver"]["window"])
        native.send(owner,"stats",["watch"],stats=check_active(True))''')
    edit('        arc_listen(r,owner,active_links,model,db)\n','''        arc_listen(r,owner,active_links,model,db)
        rs_verify(r,r.get("back",r))
        native.send(arc_owner(),"close",["release"])
''')
    edit('        if lease:\n','''        if native is not None:
            try:native.finish()
            except Exception as e:note("rust exit",e)
        if lease:
''')
    edit('    r["applied"]=[]\n    for p in (3,1):','''    r["applied"]=[]
    for p in rs_plan(r.get("published",pre)):''')
    edit('        advance("settled",','''        native.send(arc_owner(),"readback",["listen"],link=rs_link(r["regenerated"]))
        advance("settled",''')
    if experiment=="switch":
        edit('            frames.append(f)\n            require(f["owner"]','''            frames.append(f)
            rs_frame(f)
            require(f["owner"]''')
        edit('        step=r[label]=dict(request=CLOCK(),transition=[],frames=[])','''        rs_verify(r,r.get("away",r))
        native.send(arc_owner(),"change",["listen"],to=port)
        step=r[label]=dict(request=CLOCK(),transition=[],frames=[])''')
        edit('        c=check_active(False)\n        require(c["input_starts"]','''        c=check_active(False)
        native.send(arc_owner(),"stats",["watch"],stats=c)
        require(c["input_starts"]''')
    elif experiment in ("auto","speaker"):
        edit("        try:trip_child(wr,old)","""        os.close(native.p.stdin.fileno())
        os.close(native.p.stdout.fileno())
        try:trip_child(wr,old)""")
        edit('        frames.append(f)\n        if changing','''        frames.append(f)
        rs_frame(f)
        if changing''')
        edit('    old=w["old"]=option_values()','''    rs_verify(r,r)
    old=w["old"]=option_values()''')
        edit('    rd,wr=os.pipe()\n    pid=os.fork()','''    native.send(arc_owner(),"change",["suspend"],to=0)
    rd,wr=os.pipe()
    pid=os.fork()''')
        edit('    for p in (3,1):\n        if links[p-1]!=CORE_LINKS[p-1]:','''    for p in rs_plan(s):
        if links[p-1]!=CORE_LINKS[p-1]:''')
        edit('    checked_snapshot(3,owner,AUTO["links"],TRIAL,db)\n    beat("transition")','''    restored=checked_snapshot(3,owner,AUTO["links"],TRIAL,db)
    native.send(arc_owner(),"readback",["listen"],link=rs_link(restored))
    beat("transition")''')
        edit('        c=check_active(False)\n        # webOS','''        c=check_active(False)
        native.send(arc_owner(),"stats",["watch"],stats=c)
        # webOS''')
    else:
        edit('        frames.append(f)\n        require(f["arc_on"]','''        frames.append(f)
        rs_frame(f)
        require(f["arc_on"]''')
    helpers='''
def rs_stock_return(r):
    # Independent cleanup runs even if the native worker is gone. A stock
    # EDID can coexist with LG's previous cached proposal for *only* port 3.
    if r.get("restore_ports")!=[3] or r.get("restore_errors"):return
    s=arc_snapshot()
    expected=BASELINE["controls"]
    stale=dict(expected,data=[dict(x,sads=WIDE_AUDIO) if x["inputPort"]==3 else x for x in expected["data"]])
    if s["controls"]!=stale:return
    arc_link(s,1)
    require(s["stock"] and audio_absent() and s["model"]==ORIGINAL and links_of(s)==LINKS and
            all(s[k]==BASELINE[k] for k in ("db","menu","state","info","cache","services")),
            "unrelated change during stock return")
    r["stock_refresh"]=True
    try:
        require(lg_app("launch",3)["ok"],"refresh stock HDMI 3")
        time.sleep(5.1)
    finally:
        arc_back()
    time.sleep(2)
def rs_plan(s):
    cmd=native.send(arc_owner(),"plan",["restrict"],link=rs_link(s))
    require(cmd["ports"] in ([],[3],[1],[3,1]) and cmd["block"]==CORE_AUDIO,"Rust EDID command")
    return cmd["ports"]
def rs_frame(f):
    native.send(f["owner"],"frame",["stable","wait","suspend"],frame=f)
def rs_verify(r,part):
    native.send(arc_owner(),"stats",["watch"],stats=part["stats"])
    native.send(arc_owner(),"verify",["verified"],log=r["log"])
'''
    edit("\narc_run(","\n"+helpers+"\narc_run(")
    compile(s,"<native ARC controller>","exec")
    return s.encode("ascii")
