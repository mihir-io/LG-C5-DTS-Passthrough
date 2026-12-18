"""Return to the Onn running NHK on HDMI 1. No service changes."""
from advert_read import *
from mat_activity import status
from core_peer import BASE
def run(pipe,pin):
    check(status()==BASE,"source not NHK")
    text=base()+source("input_switch_tv.py").split("def menu_check(")[0]+'''
system_check()
require(audio_absent() and profile()==ORIGINAL and running_audio(),"TV state")
front=foreground()
require(front in ("com.webos.app.hdmi1","com.webos.app.hdmi3"),"unexpected foreground")
if front!="com.webos.app.hdmi1":
    require(lg_app("launch",1)["ok"],"input")
    time.sleep(3.0)
print(front,foreground(),read_state())
'''
    subprocess.run(ssh(pipe,pin),input=text.encode(),timeout=18,check=True)
if __name__=="__main__":run(*sys.argv[1:3])
