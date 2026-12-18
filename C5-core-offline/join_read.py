"""Inspect the dynamic HDMI controls and the exported input bytes in the current session."""
from fedora_probe import *
def run(pipe,pin,tag):
    b=build("DTS_HD").decode().split("def lease():")[0]
    b+='\nsystem_check()\nprint(json.dumps(dict(ctrl=controls(),ports=[port_bytes(i).hex() for i in range(1,5)],identity=live_id(),count=accept_count(),row=read_state())))\n'
    check(not any(k in b for k in ("updateEdid","setConfigs","setSystemSettings","invoke_package")),"read")
    x=json.loads(subprocess.check_output(ssh(pipe,pin),input=b.encode(),timeout=16))
    with (OUT/("join-read-"+tag+".json")).open("x") as f:json.dump(x,f,indent=2)
    ctrl=x["ctrl"]
    ref=get("join-pre")
    want=profile(ref)
    print(x['row'],x["identity"],x["count"])
    print("diff",[(k,v) for k,v in ctrl.items() if k in dict(ref,**want) and v!=dict(ref,**want)[k] and k not in ("front","edid","absent")])
    print(ctrl["edid"]["data"])
    print([r for r in ctrl["edid"]["deviceInfo"] if r["outputType"]=="external_arc"])
if __name__=="__main__":run(*sys.argv[1:])
