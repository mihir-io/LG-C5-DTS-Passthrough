"""Read-only, scoped eARC and HDMI fields during a manual HD session."""
from core_peer import source,subprocess,sys,ssh,json,stamp,check
from cue_video import OUT
def go(pipe,pin,tag):
    check(tag in ("ma-02","ma-03","ma-04"),"run")
    monitor=source("vlc_observe.py").split("def audio_log(")[0]
    monitor+="""
state=[read_state()]
time.sleep(.35)
state.append(read_state())
print(json.dumps(dict(driver=os.path.isdir("/sys/module/earc_route"),samples=state)))
"""
    v=json.loads(subprocess.check_output(ssh(pipe,pin),input=monitor.encode(),timeout=8))
    v["utc"]=stamp()
    print(v)
    with (OUT/(tag+"-monitor.jsonl")).open("a") as fp:
        fp.write(json.dumps(v)+"\n")
if __name__=="__main__":go(*sys.argv[1:])
