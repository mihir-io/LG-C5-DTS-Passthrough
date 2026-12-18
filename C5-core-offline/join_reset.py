"""Reacquire the original LG ARC templates after an eARC handshake changed them."""
from fedora_probe import *
def run(pipe,pin,tag):
    b=build("PCM").decode().split("def lease():")[0]
    b+='\nNATIVE=%r\n'%get("join-read-live1")["ctrl"]["templates"]
    b+="\n"+RESTORE+"\nprint(json.dumps(restore_templates(PROFILE,LG1)))\n"
    compile(b,"<restore original eARC templates>","exec")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode(),timeout=60))
    with (OUT/("join-reset-"+tag+".json")).open("x") as f:json.dump(r,f)
    x=r["after"]
    print("Restored",r["restored"],r["alarm"],r["menu"]==get("join-pre")["menu"],r["row"])
    print("Changes",[(k,x.get(k)) for k,v in get("join-pre")["profile"].items() if x.get(k)!=v],x.get("error"))
RESTORE=r'''
def arc_setting(x):
    require(x in ("on","off"),"eARC toggle")
    return sound_luna("setSystemSettings",{"category":"sound","settings":{"eArcSupport":x}}).get("returnValue")
def restore_earc_setting():
    for i in range(4):
        m=sound_items()
        if m.get("eArcSupport")=="on":return True
        if m.get("eArcSupport")=="off":arc_setting("on")
        time.sleep(.65)
    return sound_items().get("eArcSupport")=="on"
def restore_templates(baseline,home):
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    signal.signal(signal.SIGPIPE,signal.SIG_IGN)
    system_check()
    x=controls()
    require(x["front"]==home and x["absent"] and x["templates"]==NATIVE and x["menu"]==REF["menu"] and
         x["services"]==REF["services"] and x["cache"]==REF["cache"] and
         all(x[k]==baseline[k] for k in ("db","config","connected")) and
         read_state()[8:10]==["On","0"],"unexpected stock state")
    r=dict(start=CLOCK(),before=x)
    rd,wr=os.pipe()
    child=os.fork()
    if child==0:
        os.close(wr)
        try:
            if select.select([rd],[],[],15)[0] and os.read(rd,1)==b"D":os._exit(0)
            os._exit(2 if restore_earc_setting() else 3)
        except BaseException:os._exit(4)
    os.close(rd)
    try:
        r["off"]=arc_setting("off")
        time.sleep(4.6)
        r["away"]=[sound_items(),read_state()]
    finally:
        try:
            r["restored"]=restore_earc_setting()
            if r["restored"]:os.write(wr,b"D")
        finally:
            os.close(wr)
            r["alarm"]=os.waitpid(child,0)[1]>>8
    for _ in range(32):
        time.sleep(.5)
        if read_state()[8:10]==["On","0"] and pcm_ok(snapshot()):break
    time.sleep(1)
    r["row"]=read_state()
    r["menu"]=sound_items()
    r["after"]=soft_controls()
    return r
def soft_controls():
    try:return controls()
    except Exception as e:return {"error":str(e)}
'''
if __name__=="__main__":run(*sys.argv[1:])
