"""Interpret the C5's saved sound diagnostics offline. A parsed route is
never a permit to use it. Paths are labels in a JSON file only.
"""
from collections import defaultdict
import json
import re

from firmware import check, HERE

NAMES={20:("Adec Codec",4),21:("Adec Start",4),22:("Adec Stop",4),
       80:("Mute Input",26),81:("Mute Output",14),91:("Sndout EARC OnOff",1),
       92:("Sndout EARC Outputtype",5)}
CHAIN=("input_queue","bypass","gluepw","buffer","gluepr","queue","lipsync",
       "delay","gain","bypass","gluepw","buffer","gluepr","queue","outctrlbin","output_arc")


def load_signal():
    return json.loads((HERE/"audio-readback.json").read_text(encoding="utf-8"))


def fields(lines):
    out={}
    for line in lines:
        k,sep,value=line.partition("=")
        check(sep and k and k not in out and value,"duplicate/missing field")
        out[k]=value
    return out


def prop(lines):
    values={}
    for k,v in fields(lines).items():
        if v in ("(bool)true","(bool)false"):
            values[k]=int(v=="(bool)true")
        elif re.fullmatch(r"\(int\)-?[0-9]{1,10}",v):
            values[k]=int(v[5:])
        elif k=="dec-id" and v in ("0","1"):
            values[k]=int(v)
        elif v=="<unknown_type>":
            values[k]=None
        else:
            raise ValueError("unknown property encoding")
    return values


def controls(raw):
    parsed={}
    for number,(name,size) in NAMES.items():
        header,layout,data=raw[str(number)]
        maxval=2147483647 if number<=22 else 16777215
        check(header==f"numid={number},iface=MIXER,name='{name}'" and
              layout==f"; type=INTEGER,access=rw------,values={size},min=0,max={maxval},step=0"
              and re.fullmatch(r": values=[0-9]+(,[0-9]+)*",data),"ALSA control changed")
        vals=list(map(int,data.split("=")[1].split(",")))
        check(len(vals)==size and all(0<=v<=maxval for v in vals),"control bounds")
        parsed[number]=vals
    return parsed


def node(name,direction):
    if re.fullmatch("buffer[0-9]+",name):
        return name
    match=re.fullmatch(r"([a-z][a-z0-9_]*_[0-9a-f]{8})_"+direction+r"[0-9]*",name)
    check(match,"unrecognized DSP link")
    return match[1]


def describe(data):
    # Resolve every intermediate hop. A gain name alone cannot establish
    # which chain the gain belongs to. Preserve shared-buffer identity.
    f=[fields(x) for x in data["formatChecks"]]
    check(len(f)==4 and all(x==f[0] for x in f) and
          f[0]["HDMIConnected"]==f[0]["AudioData"]=="1","unstable input")
    decs=[fields(x) for x in data["adec"]]
    owned=[v for v in decs if v["Connect"]=="HDMI_PORT3" and v["Open"]==v["Start"]=="1"]
    check(len(owned)==1 and owned[0]["UserCodec"]==f[0]["Codec"],"ambiguous decoder")
    i=int(owned[0]["AdecPortNum"])
    check(i in (0,1),"wrong ADEC")
    mixer=controls(data["alsa"])
    check(mixer[21][i*2:2*i+2]==[i,1] and mixer[22][i*2:2*i+2]==[i,0],"ADEC state")
    snd=data["sndout"]
    j=snd.index("[EARC]")
    arc,earc=fields(snd[1:j]),fields(snd[j+1:])
    check(snd[0]=="[ARC]" and arc["Open"]==arc["Connect"]=="1" and
          arc["OutputCodec"]=="Pass-Through" and earc["EArcOnOff"]=="On"
          and mixer[91]==[1] and mixer[81][5]==int(arc["Mute"]),"output state")
    def tuple5(scope):
        return [int(scope[x]) for x in ("Set_type","Codec_type","Channel_num","Sample_rate","Mix_option")]
    check(tuple5(earc)==mixer[92],"eARC disagreement")
    blocks=data["blocks"]
    for a,b in [(f"input_{i}",f"decoder_{i}"),(f"decoder_{i}",f"renderer_{i}"),
                (f"renderer_{i}","mixer_0"),("mixer_0","output_3")]:
        dest=b+("_in0" if b=="output_3" else "_in100")
        check([x for x in blocks if x.endswith(" -> "+dest) or x.startswith(a+"_out100 -> ")]
              ==[a+"_out100 -> "+dest],"ambiguous compressed block")
    edges=defaultdict(list)
    incoming=defaultdict(list)
    for line in data["links"]:
        a,b=line.split(" -> ")
        src,dst=node(a,"out"),node(b,"in")
        edges[src].append((a,dst))
        incoming[dst].append(src)
    def take(xs):
        check(len(xs)==1,"missing or ambiguous DSP connection")
        return xs[0]
    start=take([x for x in edges if x.startswith(f"hdmi{i}_")])
    def follow(src,port,types):
        path=[]
        for kind in types:
            dst=take([x for a,x in edges[src] if port is None or a==src+port])
            check(incoming[dst]==[src] and dst not in path and
                  (re.fullmatch("buffer[0-9]+",dst) if kind=="buffer" else
                   re.fullmatch(kind+"_[0-9a-f]{8}",dst)),"DSP chain mismatch")
            path.append(dst)
            src,port=dst,None
        return path
    chain=follow(start,"_out1",CHAIN)
    dec=follow(start,"_out0",("input_queue","decoderbin"))[-1]
    groups={}
    for path,lines in data["properties"].items():
        match=re.fullmatch(r"/proc/aaudio/processors/dsp([012])/([a-z_0-9]+)/([0-9a-f]{8})",path)
        check(match and int(match[3][:2],16)==int(match[1])+2,"bad DSP namespace")
        ident=match[2]+"_"+match[3]
        check(ident not in groups,"ambiguous instance")
        groups[ident]=prop(lines)
    hdmi,gain,out,decoder=(groups[n] for n in (start,chain[8],chain[-2],dec))
    check(chain[9] in groups and chain[-1] in groups and
          hdmi["hdmi-port"]==3 and hdmi["sampling-freq"]==int(f[0]["SamplingRate"]) and
          decoder["dec-id"]==i and hdmi["start"]==1,"input conflict")
    return dict(adec=i,source=start,decoder_bin=dec,decoder_uid=decoder["decoder-uid"],
                gain=chain[8],bypass=chain[9],control=chain[-2],sink=chain[-1],
                chain=[start]+chain,codec=owned[0]["CurCodec"],carrier=owned[0]["UserCodec"],
                mixer_earc=mixer[92],arc=tuple5(arc),mixer_mute=mixer[81][5],
                gain_mutes=[gain["mute-input"],gain["mute-output"]],
                output_mute=out["mute-output"],hal_mute=None,
                independent_renderer_hold=None,receiver_mute=None,armable=False)
