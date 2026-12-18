"""Local Linux playback simulation. No ADB, SSH, ALSA or audio hardware."""
import contextlib, hashlib, io, json, os, subprocess, time
from types import SimpleNamespace
from unittest.mock import patch
from pcm_process import Fixture
from format_host import make_program, summarize, check

class Change(Fixture):
    start=None

    def setting(self,cmd,**kw):
        super().setting(cmd,**kw)
        if self.start is None:
            self.start=time.monotonic()

    def offset(self):
        return time.monotonic()-self.start if self.start is not None else -1

    def read(self,path,mode):
        t=self.offset()
        if path.endswith("/lstatus"):
            return io.BytesIO(("= ES  in/out byte            : %d/0\n" % int(32000*max(t,0))).encode())
        data=super().read(path,mode).read()
        if t>.45 and path.endswith("/dot_module_connection"):
            data=data.replace(b"shared_buf_0000000000000002",b"shared_buf_0000000000000005")
        if t>.45:
            data=data.replace(b"Underflow=19",b"Underflow=45").replace(b"underflow-count=(int)19",b"underflow-count=(int)45")
        if .45<t<3.5:
            if path.endswith("/hdmi"):
                data=data.replace(b"PCM",b"NO_AUDIO" if t<.55 else b"AC3")
            elif path.endswith("/adec.p1"):
                data=data.replace(b"CurCodec=PCM",b"CurCodec=AC3").replace(b"SrcChannel=2",b"SrcChannel=6")
            elif path.endswith("/sndout"):
                data=data.replace(b"Codec_type=1",b"Codec_type=2").replace(b"Channel_num=2",b"Channel_num=0")
            elif path.endswith("hdmi1/021c0001/prop"):
                data=data.replace(b"codec=(int)0",b"codec=(int)1").replace(b"mode=(int)0",b"mode=(int)1")
            elif path.endswith("outctrlbin/032e0002/prop") and self.case=="release" and .82<t<1.03:
                data=data.replace(b"mute-output=(bool)true",b"mute-output=(bool)false")
        return io.BytesIO(data)

    def query(self,cmd,**kw):
        s=super().query(cmd,**kw)
        if .45<self.offset()<3.5:
            s=s.replace(b"values=2,1,2,0,0",b"values=2,2,0,0,0")
        return s

def run(case):
    fixture=Change(case)
    program=make_program(True)
    captured=io.StringIO()
    kernel=SimpleNamespace(release="5.4.268-329.ptl4tv.5")
    with patch("builtins.open",side_effect=fixture.read), patch.object(os,"uname",return_value=kernel), \
            patch.object(subprocess,"check_output",side_effect=fixture.query), \
            patch.object(subprocess,"run",side_effect=fixture.setting), contextlib.redirect_stdout(captured):
        exec(compile(program,"<simulated>","exec"),{})
    lines=captured.getvalue().splitlines()
    report=json.loads(lines[-1][7:])
    v=summarize(report)
    print(case,fixture.attempts,lines[:-1],v["AC3"],v["software_held"],report.get("loss"),
          report["baseline_back"],report["errors"],flush=True)
    if case=="idle":
        check(not fixture.attempts and "HELD" not in lines,"idle")
    else:
        check(fixture.attempts==[1,0] and report["baseline_back"],"restore")
        if case=="reject":
            check("HELD" not in lines and report["errors"],"rejected hold")
        else:
            check("HELD" in lines and v["PCM_brackets"] and v["AC3"]>95 and v["detailed_AC3"]>16,"observation")
            check(v["software_held"]==(case=="healthy") and ("STOP" in lines)==(case=="release"),"mute loss")
    while True:
        try:os.waitpid(-1,0)
        except ChildProcessError:break

if __name__=="__main__":
    print(hashlib.sha256(make_program(True)).hexdigest())
    for case in ("idle","reject","healthy","release"):
        run(case)
