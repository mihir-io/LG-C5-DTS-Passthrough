"""Find the TV's read-only PC and game status indicators."""
from advert_read import *
def run(pipe,pin,tag):
    src=base()+r'''
system_check()
x={"front":foreground()}
for name in ("scaler/main.p0","vpq/pq-status","vbe/vbe-status"):
    lines=raw("/proc/lgtv-driver/"+name).decode("ascii","replace").splitlines()
    x[name]=[s for s in lines if re.search(r"(?i)\bpc|pc_mode|pcmode|game|allm|hdmi|vfreq|latency|deep.?colou?r|444|4:4:4|vrr|rgb|input.*(fr|width|mode|type)",s) and len(s)<170][:24]
print(json.dumps(x))
'''
    check("setSystemSettings" not in src,"read only")
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=src.encode("ascii"),timeout=20))
    with (OUT/("displinks-"+tag+".json")).open("x") as f:json.dump(r,f,indent=2)
    print(str(r)[:2400])
if __name__=="__main__":run(*sys.argv[1:])
