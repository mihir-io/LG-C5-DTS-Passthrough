"""Fedora transport. No daemon, file, desktop routing or default-device changes."""
from advert_fedora import CALL,subprocess,check
from core_peer import stamp,source,checked
from cue_video import OUT
import base64,json,zlib,select,time,threading,queue
STOCK="2f3ae2a131c72dcc0f1417739d21b098e60119a0581c94ee9cdc20258cdad5f6"
TRIAL="c150d2a9f3783fa9788ba8337c8c2b65b1b5b4c8c6d5c0bb288709cbbbddfb20"
FILES={"DTS":("sync","d96f8fe5b2da5bf473bc2bd81f2da3994419ebbbae0d7f9cce0e038d711254b1","59b5aa53025cc5269451d139909eef77840c591362e303946e9a255cadd79c2a"),
 "DTS_HD":("ma24","43fbd6f448430772f92f07c3fb80d4906aeff7471cfcd7f7459e740ab5dc80b3","a62f1e9d0ce3e854317b633f2b0dd70eff08ac44fa82db1bdff52c931b8988f7")}
def pack(codec):
    if codec=="PCM":return bytes(196608)
    file,digest,pin=FILES[codec]
    data=(OUT/(file+".dts")).read_bytes()
    hd=codec=="DTS_HD"
    check(checked(data)==digest,"input hash")
    def run(*args):
        return subprocess.check_output(["ffmpeg","-v","error","-xerror","-f","dts","-i","pipe:0",
            "-frames:a","96",*args,"pipe:1"],input=data,timeout=15)
    sample=run("-f","s32le")
    check(sample==bytes(512*96*6*4),"not silent")
    carrier=run("-c:a","copy","-dtshd_rate","768000" if hd else "0","-f","spdif")
    stride=32768 if hd else 2048
    check(len(carrier)==stride*96 and checked(carrier)==pin,"IEC stream")
    for i in range(0,len(carrier),stride):
        b=carrier[i:i+stride]
        check(b[:6]==bytes.fromhex("72f81f4e"+("1104" if hd else "0b00")),"IEC preamble")
        if hd:
            # 16-bit little-endian carrier words. Require both the extension
            # substream and its lossless component in every packed frame.
            ext=b.find(bytes.fromhex("58642520"),24)
            xll=b.find(bytes.fromhex("a2414795"),ext+4)
            check(b[20:24]==bytes.fromhex("fe7f0180") and 24<ext<xll,"DTS-HD MA payload")
    return carrier

def program(codec):
    b=pack(codec)
    text="CODEC=%r\nPIN=%r\nEDID=%r\nDATA=%r\n"%(codec,checked(b),STOCK if codec=="PCM" else TRIAL,
                base64.b64encode(zlib.compress(b)).decode())
    text+=source("fedora_player.py")
    compile(text,"<fedora>","exec")
    return text.encode("ascii")

class Peer:
    def __init__(self,codec,script):
        self.q=queue.Queue()
        self.records=[]
        self.proc=subprocess.Popen(CALL+["python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(script))+"))'"],
                 stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.proc.stdin.write(script)
        self.proc.stdin.flush()
        self.th=threading.Thread(target=self.pump,daemon=True)
        self.th.start()
    def pump(self):
        try:
            for line in self.proc.stdout:
                x=json.loads(line)
                self.records.append(x)
                self.q.put(x)
        finally:self.q.put(["exit",None])
    def send(self,letter):
        self.proc.stdin.write(letter)
        self.proc.stdin.flush()
    def close(self):
        try:
            if self.proc.poll() is None:self.send(b"F")
        except OSError:pass
        self.proc.stdin.close()
        status=self.proc.wait(timeout=13)
        self.th.join(2)
        return dict(exit=status,events=self.records,stderr=self.proc.stderr.read().decode("ascii","replace")[-230:])
if __name__=="__main__":
    for c in ("PCM","DTS","DTS_HD"):print(c,len(program(c)))
