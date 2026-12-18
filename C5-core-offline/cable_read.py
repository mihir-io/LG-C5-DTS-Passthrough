from advert_read import *
s=base()+r'''
for n in range(4):
    p=raw("/proc/lgtv-driver/hdmi_status/hdmi.p%d"%n).decode("ascii","replace")
    print(n, [l for l in p.splitlines() if re.search("hpd|5v|5_v|cable|vcc|connected|video_width|avmute|link_port|link_state",l,re.I)])
print(foreground(), read_state(),sound_items(),luna_audio("getARCState").get("arcActivation"), audio_absent())
print([edid_digest(i) for i in range(1,5)])
'''
if __name__=='__main__':print(subprocess.check_output(ssh(*sys.argv[1:3]),input=s.encode("ascii"),timeout=20).decode().strip())
