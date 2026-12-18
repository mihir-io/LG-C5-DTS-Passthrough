"""Read-only checks on the C5. Concatenated after pcm_observe.py.
The PCM baseline is intentionally unmuted. This observer cannot authorize audio.
"""
if "snapshot" not in globals():
    from pcm_observe import (AUDIO, DSP, KEYS, PCM, raw, lines, verify, preview,
                             require, observed, snapshot, identity, route, CLOCK)

def link_bytes():
    # Hold the two short graph dumps in RAM. A single changed byte requires
    # a new baseline, including cases with unchanged decoder/output labels.
    return tuple(raw(DSP+"dot_"+k+"_connection") for k in ("block","module"))

class CounterPCM:
    def __init__(self,base):
        self.base=base
        require(observed(base)==(0,0,0) and base["pcm"]==PCM,"expected idle PCM output")
        self.links=link_bytes()
        require(route()=={k:base[k] for k in ("graph","source","decoder","gain","controller","output")}
                and self.links==link_bytes(),"baseline identity")
        self.under=str(base["underflow"])
        self.fmt=dict(zip(KEYS,map(str,PCM)))
        self.paths={}
        for k,dsp in (("source",0),("gain",2),("controller",1),("output",1)):
            label,uid=base[k].rsplit("_",1)
            self.paths[k]=DSP+"processors/dsp%d/%s/%s/prop"%(dsp,label,uid)
        self.read()

    def read(self):
        verify(lines(AUDIO+"hdmi"),dict(HDMIConnected="1",AudioData="1",Codec="PCM",
                                        SamplingRate="48000"))
        verify(lines(AUDIO+"adec.p1"),dict(Open="1",Connect="HDMI_PORT3",Start="1",
               AdecPortNum="1",UserCodec="PCM",CurCodec="PCM",SrcCodec="PCM",
               SrcChannel="2",SrcSamplingRate="48000",Mute="0",OutputCodec="PCM"))
        require(link_bytes()==self.links,"changed graph")
        s=lines(AUDIO+"sndout")
        arc=s[s.index("[ARC]")+1:s.index("[EARC]")]
        earc=s[s.index("[EARC]")+1:s.index("[BLUETOOTH]")]
        verify(s[s.index("[Misc]")+1:],dict(ConnectedAdec="1",MainAudioOutput="ADEC1",MainAudioPort="1"))
        verify(arc,dict(Open="1",Connect="1",OutputCodec="Pass-Through",Mute="0",
                        Underflow=self.under,**self.fmt))
        verify(earc,dict(EArcOnOff="On",Underflow=self.under,**self.fmt))
        verify(lines(self.paths["source"]),{"hdmi-port":"(int)3","sampling-freq":"(int)48000",
               "start":"(int)1","mode":"(int)0","codec":"(int)0","drop":"(bool)false",
               "drop-output-data":"(bool)false"})
        verify(lines(self.paths["gain"]),{"mute-input":"(bool)false","mute-output":"(bool)false"})
        verify(lines(self.paths["output"]),{"output-channels":"(int)2","underflow-count":"(int)"+self.under,
               "drop-output-data":"(bool)false"})
        verify(lines(self.paths["controller"]),{"drop-output-data":"(bool)false",
                                                "mute-output":"(bool)false"})
        return True

def final_pcm(base):
    final=snapshot()
    require(observed(final)==observed(base) and identity(final)==identity(base) and
            final["underflow"]==base["underflow"],"end state changed")
    return final
