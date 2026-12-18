"""Exercise the actual PCM parser with synthetic read-only status text."""
from unittest import TestCase,main
from unittest.mock import patch
import counter_pcm as cm

class Status(TestCase):
    def setUp(self):
        a=cm.AUDIO
        fmt="Set_type=2 Codec_type=1 Channel_num=2 Sample_rate=0 Mix_option=0"
        self.f={
            a+"hdmi":"HDMIConnected=1 AudioData=1 Codec=PCM SamplingRate=48000",
            a+"adec.p1":"Open=1 Connect=HDMI_PORT3 Start=1 AdecPortNum=1 UserCodec=PCM "
                         "CurCodec=PCM SrcCodec=PCM SrcChannel=2 SrcSamplingRate=48000 Mute=0 OutputCodec=PCM",
            a+"sndout":"[ARC] Open=1 Connect=1 OutputCodec=Pass-Through Mute=0 Underflow=84 "+fmt+
                       " [EARC] EArcOnOff=On Underflow=84 "+fmt+
                       " [BLUETOOTH] [Misc] ConnectedAdec=1 MainAudioOutput=ADEC1 MainAudioPort=1",
            "source":"hdmi-port=(int)3 sampling-freq=(int)48000 start=(int)1 mode=(int)0 "
                     "codec=(int)0 drop=(bool)false drop-output-data=(bool)false",
            "gain":"mute-input=(bool)false mute-output=(bool)false",
            "output":"output-channels=(int)2 underflow-count=(int)84 drop-output-data=(bool)false",
            "controller":"drop-output-data=(bool)false mute-output=(bool)false",
        }
        self.o=cm.CounterPCM.__new__(cm.CounterPCM)
        self.o.fmt=dict(zip(cm.KEYS,map(str,cm.PCM)))
        self.o.paths={k:k for k in ("source","gain","output","controller")}
        self.o.under="84"
        self.o.links=(b"input",b"output")

    def read(self,graph=None):
        with patch.object(cm,"lines",lambda name:self.f[name].split()), \
             patch.object(cm,"link_bytes",lambda:graph if graph else self.o.links):
            return self.o.read()

    def test_fields(self):
        self.assertTrue(self.read())
        with self.assertRaises(ValueError):self.read((b"input",b"other"))
        changes=0
        for name,base in self.f.items():
            for pos,field in enumerate(base.split()):
                if "=" not in field:continue
                for replacement in ("",field+" "+field,field+"X"):
                    with self.subTest(file=name,index=pos,value=replacement):
                        items=base.split()
                        items[pos]=replacement
                        self.f[name]=" ".join(items)
                        with self.assertRaises(ValueError):self.read()
                        changes+=1
                        self.f[name]=base
        print("PASS",changes,"missing, duplicate or inconsistent PCM fields plus changed links")

if __name__=="__main__":main()
