"""Read the connected 4K output's current DRM EDID and the exported HDMI ELD."""
import subprocess,hashlib,base64,json,sys,re
from advert_read import OUT,stamp,check
CALL=["ssh.exe","-o","BatchMode=yes","-o","ConnectTimeout=8","-o","StrictHostKeyChecking=yes","tester@192.0.2.114"]
READ="""d=/sys/class/drm/card1-HDMI-A-1
test "$(cat "$d/status")" = connected && test "$(cat "$d/enabled")" = enabled || exit 1
base64 -w0 "$d/edid"
echo
for p in /proc/asound/card*/eld*; do
 if test -r "$p" && grep -qE 'monitor_name[[:space:]]+.*LG' "$p"; then
  grep -E '^(monitor_present|eld_valid|sad_count|sad[0-9]+_coding_type|sad[0-9]+_channels|sad[0-9]+_rates|speakers)' "$p"
 fi
done
true"""
def observe():
    result=subprocess.check_output(CALL+[READ],timeout=16).decode().splitlines()
    b=base64.b64decode(result[0],validate=True)
    check(len(b)==128*(1+b[126]) and len(b)<=512 and not any(sum(b[i:i+128])%256 for i in range(0,len(b),128)),"bad EDID")
    return dict(utc=stamp(),digest=hashlib.sha256(b).hexdigest(),edid=b.hex(),eld=result[1:])
if __name__=="__main__":
    tag=sys.argv[1]
    check(re.fullmatch("[a-z0-9-]+",tag),"tag")
    OUT.mkdir(parents=True,exist_ok=True)
    r=observe()
    print(r['digest'],bytes.fromhex(r['edid'])[8:12].hex(),[x for x in r['eld'] if "coding" in x or "count" in x])
    with (OUT/("fedora-"+tag+".json")).open("x") as f:json.dump(r,f,indent=2)
