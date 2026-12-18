"""Rehearse the control and loaded TrueHD switches locally. No devices involved."""
import json,types,io,contextlib
from pathlib import Path
import input_switch,vlc_package
from core_peer import check

def check_switch(spec,lose=False,failed=False):
    loaded=spec in ("loaded","isolated")
    data=input_switch.program("mat-"+spec+"-01")
    tv=json.loads((Path(__file__).parent/"input-switch-live.json").read_text())["truehd"]["tv"]
    signal=tv["rows"][-1].copy()
    gap=next(s for s in tv["rows"] if s[1]=="NO_AUDIO")
    mock=types.SimpleNamespace(SIGHUP=1,SIGPIPE=2,SIG_IGN=0,signal=lambda *args:None)
    env={"mock_signals":mock}
    text=data.rsplit("\ncompare_inputs(",1)[0].replace("import signal","signal=mock_signals")
    exec(text,env)
    clock=1000000
    app=1
    commands=[]
    def change(op,n=None):
        nonlocal app
        check(op=="launch" and n in (1,2),"unexpected request")
        app=n
        commands.append(n)
        if failed and n==2:raise OSError("dismissed")
        return {"ok":True}
    def delay(s):
        nonlocal clock
        clock+=round(1000000*s)
    def read():
        return [clock]+(signal if app==1 and not (lose and commands) else gap)[1:]
    env.update(NOW=lambda:clock,foreground=lambda:"com.webos.app.hdmi"+str(app),lg_app=change,
        os=types.SimpleNamespace(path=types.SimpleNamespace(isdir=lambda path:loaded),
                                  stat=lambda _:types.SimpleNamespace(st_ino=42)),
        time=types.SimpleNamespace(sleep=delay),read_state=read,
        subprocess=types.SimpleNamespace(check_output=lambda *a,**k:b"",DEVNULL=None,SubprocessError=Exception),
        values=lambda name:{"AudioData":int(app==1),"Codec":read()[1],"SamplingRate":read()[2]})
    with contextlib.redirect_stdout(io.StringIO()) as out:
        env["compare_inputs"]("MAT",30,2,spec)
    t=json.loads(out.getvalue())
    check(bool(t["errors"])==failed and t["final"] and t["back"] and commands==[2,1]
          and t["driver_after"]==loaded,"return or driver state")
    if not failed:
        a,b=[x[0] for x in t["events"] if x[1]=="request"]
        check(b-a==30000000 and len(t["monitor"])>=41,"dwell")
        check((t["rows"][-1][1]=="NO_AUDIO")==lose,"audio state")
if __name__=="__main__":
    for spec in ("stock","profile","loaded","isolated"):
        check_switch(spec)
        check_switch(spec,lose=True)
        check_switch(spec,failed=True)
        print(spec,"returned HDMI 1 on success, audio loss and a failed HDMI 2 launch")
    control=vlc_package.profile_control()
    resident=vlc_package.bundle(True,True,True,True,True)
    check(b"vlc_trial(None)" in control and b"driver_owner" not in control and b"driver_owner" in resident,
          "wrong device program")
    print("Control has no driver payload. Both temporary programs compiled.")
