"""Read just backing store and lifetime of two known LG configuration snapshots."""
from advert_read import *
CODE=r'''
system_check()
print(raw("/etc/palm/schemas/configd/ConfigdService.setConfigs.schema").decode("ascii","replace")[:1690])
print([n for n in os.listdir("/etc/palm/schemas/configd") if "onfig" in n])
p="/var/preferences/configd_factory_db.json"
for name in (p,p.replace("_factory",""),"/tmp"):
    s=os.stat(name)
    print(name,s.st_dev,"age",round(time.time()-s.st_mtime),"boot",round(CLOCK()/1e6))
    for row in lines("/proc/self/mountinfo"):
        z=row.split()
        if z[2]=="%d:%d"%(os.major(s.st_dev),os.minor(s.st_dev)) and z[4] in ("/var","/tmp","/var/preferences"):
            print(z[4],z[z.index("-")+1:z.index("-")+3])
for n in ("/lib/systemd/system/configd.service","/usr/lib/systemd/system/configd.service"):
    if os.path.isfile(n):print([s for s in lines(n) if s.startswith("Exec")])
for n in ("/usr/sbin/configd","/usr/bin/configd"):
    if os.path.isfile(n):
        print(n,[s.decode() for s in re.findall(rb"[\x20-\x7e]{5,}",open(n,"rb").read())
            if re.search(rb'configd_factory_db|tempConfig|volatile|persist|setConfigs',s,re.I) and len(s)<115][:23])
print(profile(),read_state(),audio_absent())
'''
if __name__=="__main__":subprocess.run(ssh(*sys.argv[1:3]),input=(base()+CODE).encode(),timeout=18,check=True)
