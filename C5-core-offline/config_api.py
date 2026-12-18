"""Obtain only the LG service executable for its setConfigs argument parsing."""
from core_peer import ssh,sys,subprocess,checked,check,ROOT
dest=ROOT/"inputs"/"edid"/"configd"
command="""import hashlib,sys
data=open('/usr/sbin/configd','rb').read()
assert data.startswith(b'\\x7fELF') and 0<len(data)<12000000
sys.stdout.buffer.write(hashlib.sha256(data).digest()+data)
"""
if __name__=="__main__":
    b=subprocess.check_output(ssh(*sys.argv[1:3]),input=command.encode("ascii"),timeout=30)
    check(b[:32].hex()==checked(b[32:]),"copy mismatch")
    if not dest.exists():
        with dest.open("xb") as out:out.write(b[32:])
    check(checked(dest.read_bytes())==b[:32].hex(),"version changed")
    print(len(b)-32,b[:32].hex())
