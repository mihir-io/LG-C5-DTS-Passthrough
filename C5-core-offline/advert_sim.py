"""Check only the two measured dynamic eARC profiles. No hardware access."""
import hashlib,json,runpy
from firmware import HERE,load,check
ROOT=HERE/"inputs"/"edid"
OLD="2c0f7f07150750570600675400"
NEW="320f7f071507505706003d1ec05f7e07675400"
SPEAKER="835f0000"
PIN={1:"29809a6e4e6cc133d5440ee486b4fb1a656d4e5e46347e25dd36581d353bdb1a",
     3:"2f3ae2a131c72dcc0f1417739d21b098e60119a0581c94ee9cdc20258cdad5f6"}
def sha(b):return hashlib.sha256(b).hexdigest()
def replace(data,before,after):
    check(len(data)==128*(1+data[126]) and data[:8]==bytes.fromhex("00ffffffffffff00"),"header")
    check(all(sum(data[p:p+128])%256==0 for p in range(0,len(data),128)),"checksum")
    off,=[i for i in range(128,len(data),128) if data[i]==2]
    s=data[off:off+128]
    check(s[1]==3 and 4<s[2]<=127 and s[s[2]:127].strip(b"\0")==b"","CTA padding")
    blocks=[]
    i=4
    while i<s[2]:
        end=i+1+(s[i]&31)
        check(i<end<=s[2],"CTA block length")
        blocks.append(s[i:end].hex())
        i=end
    check([v for v in blocks if int(v[:2],16)>>5==1]==[before] and
          [v for v in blocks if int(v[:2],16)>>5==4]==[SPEAKER],"audio or speaker block")
    blocks[blocks.index(before)]=after
    body=bytes.fromhex("".join(blocks))
    check(len(body)<=123,"CTA capacity")
    block=(s[:2]+bytes([4+len(body),s[3]])+body).ljust(127,b"\0")
    return data[:off]+block+bytes([-sum(block)%256])+data[off+128:]
def expected(baseline,port):
    check(port in PIN,"only the measured dynamic sources")
    b=bytes.fromhex(baseline["ports"][port-1])
    check(sha(b)==PIN[port] and baseline["profile"]["templates"][port-1]==OLD,"baseline")
    new=replace(b,OLD,NEW)
    check(replace(new,NEW,OLD)==b,"nonreversible profile")
    if port==1:check(sha(new)=="dbae8a2490cc580b8c73a89ebee8664ee812e8b108e2dfe766699f328f4c60ae","previous HDMI 1 capture")
    return b,new
def verify():
    hashes=json.loads((HERE.parent/"C5-Multichannel-EDID-evidence.json").read_text())["softwareSha256"]
    for name in ("extinput-integration","eim","libhdmi-conn-protocol.so.1.0.0","libarccontrollerLib.so.1.0.0"):
        check(sha((ROOT/name).read_bytes())==hashes[name],"version "+name)
    img,_=load()
    check(all(s in img for s in (b"V4L2_CID_EXT_HDMI_EDID",b"HDMI21_HAL_Rx_Set_EDID",b"Set Internal EDID from MW")),"C5 receiver")
    helper=runpy.run_path(str(HERE.parent/"C5-Multichannel-EDID-replay.py"))
    replay=helper["Replay"](ROOT,0)
    arm=helper["arm"]
    # Stop at the two paths immediately following LG's compare, before I/O.
    replay.exits={0x283a8:"changed",0x283ea:"same"}
    obj=0x160000
    base=json.loads((HERE/"build"/"advertise"/"hdmi1.json").read_text())
    for p in (1,3):
        a,b=expected(base,p)
        for x,y in ((a,b),(b,b),(b,a),(a,a)):
            replay.cpu.mem_write(obj+0x10,x.ljust(512,b"\0"))
            replay.cpu.mem_write(obj+0x210,y.ljust(512,b"\0"))
            check(replay.run(0x2838c,obj)==("same" if x==y else "changed"),"compare")
        print("port",p,len(a),"stock",sha(a),"trial",sha(b))
    # Simulate the decision after a successful write for a connected port.
    replay.exits={0x1ce20:"renegotiate",0x1cdf2:"done",0x1cdf8:"declined"}
    replay.words(obj+4,obj+0x1000)
    replay.words(obj+0x20,obj+0x2000)
    replay.cpu.mem_write(obj+0x1000+0x3a,b"\1")
    for rc,ask,expect in ((0,1,"renegotiate"),(0,0,"done"),(1,1,"declined")):
        replay.cpu.mem_write(obj+0x2000+0x6f0,bytes([ask]))
        check(replay.run(0x1cdda,rc,registers={arm.UC_ARM_REG_R4:obj})==expect,"HPD decision")
    print("Two byte-exact round trips, eight compare decisions and three hot-plug decisions passed.")
if __name__=="__main__":verify()
