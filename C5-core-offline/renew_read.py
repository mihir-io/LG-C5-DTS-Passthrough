"""Read the C5 audio output fields. Store only the local record."""
from advert_read import *
def run(pipe,pin,label):
    check(re.fullmatch("[a-z0-9-]+",label),"label")
    b=base()+"""
system_check()
with open("/proc/lgtv-driver/audio/sndout","r") as f:
    fields=f.read(32768)
print(json.dumps(dict(fields=fields,utc_clock=CLOCK(),audio=read_state(),absent=audio_absent())))
"""
    x=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode(),timeout=16))
    with (OUT/("renew-fields-"+label+".json")).open("x") as f:json.dump(x,f,indent=2)
    print(x["fields"][:3600])
if __name__=="__main__":run(*sys.argv[1:])
