"""Single-read output snapshot, independent of the HDMI input and decoder."""
def output_ports():
    with open("/proc/lgtv-driver/audio/sndout","r",encoding="ascii") as f:
        data=f.read(32768).splitlines()
    result={}
    for name,fields in (("OPTIC","Open Connect Light Mute OutputCodec Codec_type Channel_num Sample_rate"),
                        ("ARC","Open Connect Mute OutputCodec Codec_type Channel_num"),
                        ("EARC","EArcOnOff Codec_type Channel_num")):
        section={}
        for line in data[data.index("["+name+"]")+1:]:
            if line.startswith("["):break
            k,sep,v=line.partition("=")
            if sep:section[k]=v
        result[name]=[section[k] for k in fields.split()]
    return [CLOCK(),result["OPTIC"],result["ARC"],result["EARC"]]
