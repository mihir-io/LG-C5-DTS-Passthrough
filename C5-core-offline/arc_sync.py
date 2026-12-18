"""Offline validation and assembly for the attended C5 sync pass."""
import base64
import subprocess
import zlib
from advert_read import source
from arc_edid import digest
from arc_stock import source_program
from firmware import HERE,check

SYNC_PIN="5a8425696e4840750ad512d5e80cf9d0f41c6f3ee3c72ae39e7f2f207039cf4b"
TRACK_PIN="d96f8fe5b2da5bf473bc2bd81f2da3994419ebbbae0d7f9cce0e038d711254b1"


def track():
    from cue_sync import decode
    path=HERE/"build/cue/sync.dts"
    audio=path.read_bytes()
    check(digest(audio)==TRACK_PIN,"different audio")
    peak,err=decode(str(path))
    check(peak==[0,0,2921,0,0,0] and max(map(abs,err))<=3,"channel, level or timing")
    raw=subprocess.check_output(["ffmpeg","-v","error","-xerror","-f","dts","-i","pipe:0",
        "-c:a","copy","-f","spdif","pipe:1"],input=audio,timeout=16)
    check(digest(raw)==SYNC_PIN and len(raw)==1500*2048 and all(
          raw[i:i+8]==bytes.fromhex("72f81f4e0b000020") for i in range(0,len(raw),2048)),
          "invalid core framing")
    return raw


def clocked_source(plan, *, audible=False, channels=False):
    codec="DTS" if audible else "PCM"
    base=source_program(codec,plan,generated=audible).decode("ascii")
    text=base.split("    p=subprocess.Popen(cmd,",1)[0]
    check(text.count("def main():")==1 and "AES%d" in text and "--fatal-errors" in text,
          "player structure")
    if channels:
        import arc_channels
        raw=arc_channels.track() if audible else bytes(3072000)
    else:
        raw=track() if audible else bytes(3072000)
    header=text.splitlines()
    check(header[0]==("CODEC=%r"%codec) and header[1].startswith("PIN=")
          and header[2].startswith("EDID=") and header[3].startswith("DATA="),"carrier header")
    header[1]="PIN=%r"%digest(raw)
    header[3]="DATA=%r"%base64.b64encode(zlib.compress(raw)).decode("ascii")
    text="\n".join(header)+"\n    play_clocked(cmd,raw,want)\n"
    if channels:
        text+="\nCHANNEL_CUES=%r\n"%((arc_channels.TITLES,arc_channels.MARKS),)
    text+="\nAUDIBLE=%r\n"%audible+source("arc_screen_fedora.py")+"\nmain()\n"
    compile(text,"<Fedora sync>","exec")
    return text.encode("ascii")


def screen_result(fed, *, channels=False):
    samples=[v for k,v in fed["events"] if k=="sample"]
    check(len(samples)>25 and all(len(v)==6 and v[1] for v in samples)
          and all(a[4]<b[4] for a,b in zip(samples,samples[1:])),"incomplete clock")
    marks=samples[-1][5]
    check(len(marks)==(6 if channels else 8) and all(0<=x<65 for x in marks),
          "incomplete cue timing")
    if channels:
        check(samples[-1][4]>=14*48000,"incomplete bass cue")
    return marks
