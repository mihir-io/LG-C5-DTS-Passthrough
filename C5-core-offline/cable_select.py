"""Ask LG to refresh its own capabilities by selecting the connected port. No menu changes."""
from fedora_probe import *
def run(pipe,pin,label):
    ref=get("cable-pre")
    check(status()==BASE and safe_input()==LINK,"NHK")
    b=build("PCM").decode().split("def signal_sample(")[0]
    b+="\nALT=%r\n"%get("cable-post2")["profile"]["ports"][2]+r'''
system_check()
def confirm_rest():
    x=controls()
    require(x["absent"] and all(x[k]==REF[k] for k in ("menu","services","cache")) and
        all(x[k]==v for k,v in PROFILE.items() if k!="ports") and
        x["ports"][:2]+x["ports"][3:]==PROFILE["ports"][:2]+PROFILE["ports"][3:],"unexpected changes")
    return x["ports"][2]
d=confirm_rest()
require(d in (ALT,PROFILE["ports"][2]) and foreground()==LG1 and pcm_ok(snapshot()),"initial route")
r=dict(before=d,observed=[])
record,=[v for v in edid_records()["data"] if v["inputPort"]==3]
if d==ALT or record["sads"]!=BLOCKS[ORIGINAL] or record["ctrlType"]!=2:
    pid,fd=lease()
    try:
        require(lg_app("launch",3)["ok"],"selection")
        for _ in range(12):
            time.sleep(.55)
            r["observed"].append([CLOCK(),foreground(),edid_digest(3)])
        r["selected"]=confirm_rest()
    finally:
        try:
            back_home()
            os.write(fd,b"D")
        finally:
            os.close(fd)
            r["guard"]=os.waitpid(pid,0)[1]>>8
time.sleep(1.65)
r["final"]=snapshot_hdmi()
print(json.dumps(r))
'''
    check(not any(k in b for k in ("setConfigs","setSystemSettings","updateEdid","invoke_package")),"selection only")
    compile(b,"<stock selection>","exec")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode("ascii"),timeout=49))
    with (OUT/("cable-selection-"+label+".json")).open("x") as f:json.dump(r,f)
    print(r["before"],r.get("selected"),r.get("guard"),r["final"]["profile"]["ports"][2],r["final"]["row"])
if __name__=="__main__":run(*sys.argv[1:])
