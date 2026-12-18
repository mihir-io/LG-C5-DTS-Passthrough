"""Return only HDMI presence, decoder and ARC mode for the switch comparison."""
from advert_read import *
CODE=r'''
system_check()
a=request_audio("getAllInputStatus","eim",{})
print(list(a.keys()))
for k in a:
    if isinstance(a[k],list):
        for dev in a[k]:
            if isinstance(dev,dict) and "HDMI" in str(dev.get("id","")).upper():
                print({key:value for key,value in dev.items() if key in ("id","connected","connect","port","signal","active","isConnected","hdmiPort")})
print(read_state(),foreground(),profile_snapshot(ORIGINAL)["config"],audio_absent())
'''
if __name__=="__main__":
    subprocess.run(ssh(*sys.argv[1:3]),input=(base()+CODE).encode("ascii"),timeout=22,check=True)
