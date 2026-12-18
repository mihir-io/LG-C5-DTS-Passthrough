"""Read-only private copies of the known C5 EDID components for offline replay."""
from core_peer import ssh,sys,subprocess,json,checked,check,ROOT
import io,tarfile
FOLDER=ROOT/"inputs"/"edid"
def collect(pipe,pin):
    hashes=json.loads((ROOT.parent/"C5-Multichannel-EDID-evidence.json").read_text())["softwareSha256"]
    names=("extinput-integration","eim","libhdmi-conn-protocol.so.1.0.0","libarccontrollerLib.so.1.0.0",
           "libluna-service2++.so.3.21.2","libextinput-service.so.1.0.0")
    FOLDER.mkdir(parents=True,exist_ok=True)
    need=[n for n in names if not (FOLDER/n).exists()]
    if need:
        code="""import sys,os,tarfile
with tarfile.open(mode='w|',fileobj=sys.stdout.buffer) as a:
    for n in """+repr(need)+""":
        paths=[d+'/'+n for d in ('/usr/bin','/usr/sbin','/usr/lib','/lib','/usr/lib/ls2','/usr/lib/extinput') if os.path.isfile(d+'/'+n)]
        if paths:
            p=os.path.realpath(paths[0])
            if 0<os.stat(p).st_size<16000000:a.add(p,arcname=n,recursive=False)
"""
        buf=subprocess.check_output(ssh(pipe,pin),input=code.encode(),timeout=55)
        with tarfile.open(mode='r:',fileobj=io.BytesIO(buf)) as tar:
            for member in tar:
                check(member.name in need and member.isfile() and 0<member.size<16000000,"unexpected component")
                b=tar.extractfile(member).read()
                check(checked(b)==hashes[member.name],"version change "+member.name)
                with (FOLDER/member.name).open("xb") as f:f.write(b)
    for n in names:
        p=FOLDER/n
        print(n,p.stat().st_size if p.is_file() and checked(p.read_bytes())==hashes[n] else 'missing')
if __name__=="__main__":collect(*sys.argv[1:3])
