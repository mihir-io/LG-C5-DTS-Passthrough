"""Offline evidence checks for the first unmuted VLC trial. No device I/O."""
from pathlib import Path
from types import SimpleNamespace
import io,json,queue,re
from vlc_dts import BASE,LINK,TRIAL_LINK,PIN,DEX,checked,check,confirm_tail,player_watch

def replay(r):
    # The original run recorded the Onn's terminal lines, but no exit code.
    # Exercise both exit outcomes as local tests, never fill in a live field.
    events=queue.Queue()
    payload=("\r\n".join(r["player"])+"\r\n").encode()
    player_watch(events,SimpleNamespace(stdout=io.BytesIO(payload)))
    lines=[]
    for _ in range(len(r["player"])):
        tag,line=events.get(timeout=1)
        check(tag=="player","line type")
        lines.append(line)
    check(events.get(timeout=1)==("player_done",None) and lines==r["player"],"completion lost")
    for case,code,active,expected in ((lines,0,True,b"F\n"),(lines,1,True,b""),
            (lines[:-1],0,True,b""),(lines[:-2]+lines[-1:],0,True,b""),
            (lines,0,False,b""),(["PCM_RETURN_ERROR"]+lines,0,True,b""),
            ([s.replace(TRIAL_LINK,LINK) for s in lines],0,True,b"")):
        tv=SimpleNamespace(stdin=io.BytesIO())
        answer=confirm_tail(tv,dict(player=case,player_exit=code,active=active))
        check(answer==bool(expected) and tv.stdin.getvalue()==expected,"wrong return signal")

def verify(e):
    m=e["media"]
    r=e["trial"]
    x=r["core"]
    d=x["driver"]
    a=e["before"]
    b=e["post"]
    check(r["video"]==PIN==m["sha256"] and r["dex"]==DEX and a["session"]==r["session"],"test identity")
    check([m[k] for k in ("codec_name","channels","sample_rate","packets","first","last")]==
          ["dts",6,"48000",1500,4.0,19.989],"fixture")
    fixture=Path(__file__).resolve().parent.parent/"Stage2-core"/"silent.dts"
    if fixture.exists():check(checked(fixture.read_bytes()*2)==m["payload_sha256"],"DTS payload")
    check(r["requests"] and r["requests"][0][0]==0 and r["focus"][-1][1]=="home" and
          all(f=="vlc" for sec,f in r["focus"] if 4<=sec<=20) and
          any(sec>=22 and f=="vlc" for sec,f in r["focus"]),"VLC")
    samples=x["samples"]
    core=[s for s in samples if s[1]=="DTS"]
    check(len(samples)==40 and all(s[8:10]==["On","0"] for s in samples),"output")
    check(len(core)==25 and all(s[2:5]==["48000","HDMI_PORT3","1"] for s in core)
          and all(p[0]<q[0] for p,q in zip(samples,samples[1:])),"DTS input")
    msg=e["driver_messages"]
    starts=[t for t,s in msg if s=="HDMI start enabled for decoder 1"]
    accepted,=[t for t,s in msg if s.startswith("hd status codec=5 output-type=3 matched=1 ")
         and s.endswith("adec1-codec=48 started=1 decoder=1: accepted")]
    formats=[(int(t)*1000000+int(u),v) for line in x["log"] for t,u,v in re.findall(
         r"^\[\s*(\d+)\.(\d{6})\].*eARC Output Format : ([01]), 48000",line)]
    check([v for _,v in formats]==["1","0"],"format pair")
    on,off=[t for t,v in formats]
    check(len(starts)==2 and d["window"]<starts[0]<accepted<on<off<starts[1]<d["stopped_us"]
          and msg[-1][1]=="unloaded","event sequence")
    check("onn_done" in r and "player_exit" not in r and not x.get("source_done") and
          x["errors"]==["unexpected activity","no confirmed source return","unexpected activity"]
          and r["player"][-2:]==["PCM_OK return "+TRIAL_LINK,"RESTORED 5,6,14"],"historic warnings")
    check(r["active"] and d["active"] and d["requested"] and d["restored"] and d["removed"]
          and d["unloaded"] and d["ram_clear"] and 33000000<d["open_us"]<36000000 and
          a["flags"]==d["flags"]==d["flags_after"]==b["flags"],"driver return")
    check(a["before"]==r["base"]["before"]==r["end"]["final"]==b["before"] and
          r["end"]["model_key_only"] and r["end"]["returned"] and r["end"]["restored"] and
          r["profile"]["temporary"]["ports"][0]==TRIAL_LINK and b["absent"] and b["ram_clear"]
          and b["identical"] and b["input"]==a["input"]==LINK and r["hdmi_back"],"stock return")
    check(all(z["row"][1:12]==["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"]
          for z in a["pcm"]+d["held_pcm"]+b["pcm"]) and len(d["held_pcm"])==len(b["pcm"])==3,
          "unmuted PCM")
    n=e["nhk"]
    check(r["tv_exit"]==0 and r["clean"] and r["reverse_removed"] and a["onn"]==r["after"]==b["onn"]==BASE
          and n["nhk_in_foreground"] and n["active_tracks"]==1 and n["moving"]
          and 0<n["last_frame_ns"][0]<n["last_frame_ns"][1],"NHK")
    replay(r)
    return dict(input_dts_samples=len(core),unmuted_samples=len(samples),non_pcm_seconds=(off-on)/1e6,
                second_start_ms_after_pcm=(starts[1]-off)/1000,receiver_report=e["receiver"]["display"],
                restored=True,original_handshake_clean=False,offline_ack_cases=7)

if __name__=="__main__":
    print(verify(json.loads(Path(__file__).with_name("vlc-dts-live.json").read_text())))
