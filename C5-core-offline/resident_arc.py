"""Passive consultation of LG's audio capability records and relevant hardware events."""
from advert_read import *
CODE=r'''
def read_arc():
    caps=luna_audio("getARCState")
    desc=luna_audio("getARCEDIDInfo")
    row=read_state()
    for x in (caps,desc):
        for key in list(x):
            if not re.search(r"arc|audio|format|codec|edid|sad|support|^returnValue",key,re.I):x.pop(key)
    r=dict(clock=CLOCK(),caps=caps,desc=desc,profile=profile(),services=identity_services(),row=row,
       absent=audio_absent(),front=foreground(),port=edid_digest(1))
    r["mounts"]={}
    for f in ("/var/preferences/configd_factory_db.json","/var/preferences/configd_db.json","/tmp"):
        path=os.path.realpath(f)
        mounts=[s.split() for s in lines("/proc/self/mountinfo") if path==s.split()[4] or path.startswith(s.split()[4].rstrip("/")+"/")]
        m=max(mounts,key=lambda v:len(v[4]))
        r["mounts"][f]=[path,m[4],m[m.index("-")+1]]
        if r["mounts"][f][-1]=="overlay":
            r["mounts"][f].append(" ".join(m)[-280:])
            d=next((k.split("=",1)[1] for k in m[-1].split(",") if k.startswith("upperdir=")),None)
            if d is None:continue
            up=max([s.split() for s in lines("/proc/self/mountinfo") if d==s.split()[4] or d.startswith(s.split()[4].rstrip("/")+"/")],key=lambda v:len(v[4]))
            r["mounts"][f]+=[d,up[4],up[up.index("-")+1]]
    r["var"]=[s[:220] for s in lines("/proc/mounts") if s.split()[1] in ("/var","/var/volatile","/tmp","/run","/var/preferences") or "var-overlay" in s]
    log=subprocess.check_output(["dmesg"],timeout=3).decode("ascii","replace")
    for line in log.splitlines():
        if not re.search(r"(alsa_decoder_codec|alsa_decoder_start|audio_hal_hdmi|hdmi_audio_|earc_route: (?:HDMI |hd status |pass match |hd name )|not suppported|codec 48|DTS_HD)",line,re.I):continue
        m=re.match(r"^\[\s*(\d+)\.(\d+)\]",line)
        if not m or int(m[1])<CLOCK()//1000000-420:continue
        r.setdefault("events",[]).append(line[-215:])
    return r
system_check()
print(json.dumps(read_arc()))
'''
def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]+",tag),"label")
    data=base()+CODE
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=data.encode("ascii"),timeout=18))
    with (OUT/("arc-"+tag+".json")).open("x") as f:json.dump(r,f,indent=2)
    print(r["row"],r["absent"],r["front"],r["caps"].keys(),r["desc"].keys())
    print(r["mounts"])
    print(r["var"])
    print(*[s for s in r.get("events",[]) if re.search(r"DTS|codec 48|not suppported|codec=5",s,re.I)][-6:],sep="\n")
if __name__=="__main__":run(*sys.argv[1:])
