"""Read-only timing and process identity for the C5's output and menu observations."""
from advert_read import *
CODE=r'''
system_check()
r=dict(row=read_state(),services=identity_services(),processes=[],menu=[],clock=CLOCK())
log=subprocess.check_output(["dmesg"],timeout=2).splitlines()
index=[i for i,line in enumerate(log) if b"earc_route: " in line]
r["log_stats"]=[len(log),len(index),index[0] if index else None,
         sum(b"audit complete; unloading" in line for line in log)]
r["removed"]=audio_absent()
r["ram_clear"]=not any(d.startswith("c5-core-") for d in os.listdir("/tmp"))
r["faults"]=sum(bool(re.search(rb"BUG:|Kernel panic|Oops:|blocked for more than|Unable to handle kernel",s)) for s in log)
for p in os.listdir("/proc"):
    if not p.isdigit():continue
    try:
        name=raw("/proc/"+p+"/comm").decode("ascii","replace").strip()
        if p in ("4429","18533") or name in ("audiod","arccontroller","settingsservice","eim","extinput-integra","aud_output"):
            r["processes"].append([p,name,raw("/proc/"+p+"/stat").decode("ascii","replace").split(") ")[-1].split()[19]])
    except (OSError,IndexError):pass
for unit in ("audiod.service","settingsservice.service"):
    r[unit]=subprocess.run(["/bin/systemctl","show","-p","MainPID","-p","ActiveEnterTimestampMonotonic","-p","NRestarts",unit],
             stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=3).stdout.decode().strip()
for i in range(3):
    at=CLOCK()
    keys=["soundOutput","soundOutputDigital","eArcSupport"]
    v=sound_call("getSystemSettings",{"category":"sound","keys":keys})
    require(v.get("returnValue") is True,"invalid narrow reply")
    r["menu"].append([CLOCK()-at,[v.get("settings",{}).get(k) for k in keys]])
    time.sleep(.2)
print(json.dumps(r))
'''
def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"label")
    dest=OUT/("health-"+tag+".json")
    check(not dest.exists(),"existing record")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=(base()+CODE).encode("ascii"),timeout=18))
    with dest.open("x") as f:json.dump(r,f,indent=2)
    print(r)
if __name__=="__main__":run(*sys.argv[1:])
