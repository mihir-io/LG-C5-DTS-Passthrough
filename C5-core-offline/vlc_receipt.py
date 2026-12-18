"""After removal, retain only audio events from the already recorded run."""
from core_peer import ssh,json,sys,re,subprocess,check
from cue_video import OUT as CAPTURE
def receipt(pipe,pin,tag):
    check(re.fullmatch(r"(run|sync|loop|manual|ma)-\d\d",tag),"name")
    r=json.loads((CAPTURE/("dts-"+tag+".json")).read_text())
    d=r["core"]["driver"]
    check(d["unloaded"] and r["end"]["restored"],"not recovered")
    a,b=d["window"],d["stopped_us"]
    cmd=r'''
import os,subprocess,re,json
assert not os.path.exists("/sys/module/earc_route")
out=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2)
rows=[]
for line in out.decode("ascii","replace").splitlines():
    m=re.match(r"^\[\s*(\d+)\.(\d{6})\]\s+earc_route: (.+)",line)
    if not m:continue
    t=int(m[1])*1000000+int(m[2])
    if START<=t<=END and m[3].startswith(("HDMI start ","HDMI type ","pass match ","HDMI DTS bypass ",
          "hd status ","DTS format changed ","unloaded")):
        rows.append([t,m[3][:165]])
print(json.dumps(rows))
'''.replace("START",str(a)).replace("END",str(b))
    rows=json.loads(subprocess.check_output(ssh(pipe,pin),input=cmd.encode(),timeout=9))
    print(rows)
    (CAPTURE/("receipt-"+tag+".json")).write_text(json.dumps(rows,indent=2)+"\n")
if __name__=="__main__":receipt(*sys.argv[1:])
