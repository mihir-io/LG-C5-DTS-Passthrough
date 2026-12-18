"""Return to the already playing Onn channel if webOS opened Home on HDMI loss."""
from advert_read import *
s=base()+source("input_switch_tv.py").split("def menu_check()")[0]+r'''
system_check()
f=foreground()
print(f)
require(f in ("com.webos.app.home","com.webos.app.hdmi3","com.webos.app.hdmi1") and
        b"link_hdmi_5v:1" in raw("/proc/lgtv-driver/hdmi_status/hdmi.p3").splitlines(),"front")
if f!="com.webos.app.hdmi1":require(lg_app("launch",1)["ok"],"launch")
for _ in range(17):
    time.sleep(.33)
    if foreground()=="com.webos.app.hdmi1" and pcm_ok(snapshot()):break
print(foreground(),read_state(),audio_absent(),profile(),sound_items())
'''
if __name__=="__main__":print(subprocess.check_output(ssh(*sys.argv[1:3]),input=s.encode("ascii"),timeout=26).decode())
