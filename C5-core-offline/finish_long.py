"""Single return of the previously owned mute on the December 16 run.
No session, new stream, profile change or driver load. Read-only by default."""
import json,re,sys,subprocess
from pathlib import Path
from core_peer import ROOT,OUT,ssh,source,check,status,BASE,stamp
from verify_core_live import pcm
from decimal import Decimal
def validate():
    run=json.loads((OUT/"long-01.json").read_text())
    log=json.loads((OUT/"long-log.json").read_text())
    a=run["core"]
    d=a["driver"]
    check(d["window"]==7525738845 and d["removed"] and d["ram_clear"] and d["requested"]
        and d["stop_error"]=="audio log rolled over" and d["flags"]==d["flags_after"]==4097,
        "wrong session")
    check(a["attempted"]==[1] and a["source_released"] and a["trailer_ack"] and
        len(d["held_pcm"])==2 and all(pcm(s,a["base"],1) for s in d["held_pcm"]) and
        pcm(a["base"],a["base"],0) and a["base"]["mixer"][5]==0,"no owned mute")
    check(run["end"]["restored"] and run["end"]["final"]==run["before"] and run["cleanup"]
        and run["onn_end"]==BASE and run["hdmi_end"]==run["before"]["ports"][0],"HDMI baseline")
    check(log["absent"] and log["bit"]==1 and log["profile"]=="TrueHD","after check")
    def stamp_us(marker):
        rows=[x.split("]")[0].strip("[ ") for x in log["log"] if x.endswith(marker)]
        check(len(rows)==1,"no unique log match")
        return int(Decimal(rows[0])*1000000)
    t1=stamp_us("eARC Output Format : 0, 48000")
    t2=stamp_us("earc_route: DTS gate restored result=0 words now 52800000 d65f03c0")
    t3=stamp_us("earc_route: unloaded")
    check(d["window"]<t1<d["window"]+d["open_us"]<=t2<t3<d["window"]+23000000,"wrong interval")
    return a["base"],run["before"],t3
READ="""
system_check()
require(audio_absent() and profile_snapshot(ORIGINAL)==baseline and
        int(raw('/proc/sys/kernel/tainted'))==4097 and not any(s.startswith('c5-core-')
        for s in os.listdir('/tmp')),'stock profile')
require(0<CLOCK()-end_time<900000000,'expired return')
bit=owner_check(base)[1]
old=settled(base,bit,CLOCK()+2000000)
require(observed(old[-1])==(bit,bit,bit),'unstable')
report=dict(before=old,bit=bit,restored=False,attempted=[])
"""
RETURN="""
if bit==1:
    require(audio_absent() and profile_snapshot(ORIGINAL)==baseline,'changed profile')
    fresh=snapshot()
    require(matches(base,fresh,1) and fresh['graph']==old[-1]['graph'] and
            fresh['underflow']==old[-1]['underflow'] and fresh['duration_us']<120000 and
            owner_check(base)==(fresh['graph'],1) and audio_absent(),'different PCM owner')
    report['attempted'].append(0)
    mixer_request(0)
    time.sleep(.12)
after=preview()['samples']
require(all(matches(base,x,0) and x['graph']==old[-1]['graph'] for x in after)
        and audio_absent() and profile_snapshot(ORIGINAL)==baseline,'postcheck')
report.update(restored=True,after=after)
"""
def run(pipe,pin,mode):
    check(mode in ("read","finish"),"mode")
    base,before,t=validate()
    check(status()==BASE,"NHK required")
    text="".join(source(n) for n in ("pcm_observe.py","pcm_window.py","format_observer.py",
        "card_stock.py","profile_read.py"))
    sample=source("core_tv.py")
    text+=sample[sample.index("def settled("):sample.index("def wait_return(")]
    text+="\nbase,baseline,end_time="+repr((base,before,t))+"\n"+READ
    path=OUT/("long-"+mode+".json")
    if mode=="finish":
        prev=json.loads((OUT/"long-read.json").read_text())
        check(prev["bit"]==1 and not prev["attempted"] and all(pcm(x,base,1)
            for x in prev["before"]) and not path.exists(),"read first")
        src=source("pcm_trial.py")
        text+=src[src.index("def mixer_request"):src.index("def fresh")]+RETURN
    text+="\nprint(json.dumps(report))\n"
    check(text.count("cset")==int(mode=="finish") and "setConfigs" not in text,"scope")
    o=json.loads(subprocess.check_output(ssh(pipe,pin),input=text.encode("ascii"),timeout=13))
    o["utc"]=stamp()
    path.write_text(json.dumps(o,indent=2)+"\n")
    print(o["bit"],o["attempted"],o["restored"],o.get("after",o["before"])[-1])
if __name__=="__main__":run(*sys.argv[1:])
