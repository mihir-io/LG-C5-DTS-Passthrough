"""Stock C5 only. No module graphs, DSP files, mixer, service calls or writes."""
import json,re,subprocess,time,os
NOW=lambda:time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1000
def values(name):
    with open("/proc/lgtv-driver/audio/"+name,"r",encoding="ascii") as fp:
        rows=fp.read(32768).splitlines()
    if name=="sndout":rows=rows[rows.index("[ARC]"):rows.index("[BLUETOOTH]")]
    return {a:b for a,sep,b in (s.partition("=") for s in rows) if sep}
def read_state():
    h=values("hdmi")
    d=values("adec.p1")
    s=values("sndout")
    return [NOW(),h["Codec"],h["SamplingRate"],d["Connect"],d["Start"],d["CurCodec"],
            d["SrcChannel"],d["Mute"],s["EArcOnOff"],s["Mute"],s["Codec_type"],
            s["Channel_num"],s["Underflow"]]
def audio_log():
    out=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=1)
    return [x[-180:] for x in out.decode("ascii","replace").splitlines()
        if re.search(r"_cb_output_status|audio_hal_earc_set_output_format|alsa_decoder_hdmi_audiomode_get",x)][-16:]
def watch(tv):
    if os.path.isdir("/sys/module/earc_route"):raise ValueError("unexpected module")
    state=read_state()
    if not(state[1:7]==["PCM","48000","HDMI_PORT3","1","PCM","2"] and
       state[7:12]==["0","On","0","1","2"]):raise ValueError("not stock PCM "+repr(state))
    print(json.dumps(["base",state]),flush=True)
    if not tv:return
    started=NOW()
    seen=set()
    while NOW()-started<40000000:
        for line in audio_log():
            m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
            if m and int(m[1])*1000000+int(m[2])>=started and line not in seen:
                seen.add(line)
                print(json.dumps(["log",line]),flush=True)
        try:print(json.dumps(["sample",read_state()]),flush=True)
        except (ValueError,KeyError):pass
        time.sleep(.8)
