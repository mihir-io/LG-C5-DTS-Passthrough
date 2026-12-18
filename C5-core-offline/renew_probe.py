"""Separate sound-menu test and Fedora source. Neither can write EDIDs."""
from fedora_probe import *
import fedora_probe as original

def passive(codec,path):
    if codec=="PCM":
        check(path=="optical","PCM control")
        x=build(codec).decode().replace("PATH='listen'","PATH='optical'")
        change=source("fedora_change_tv.py")
        pre=change[:change.index('    hz=')]
        trip=pre+'''    watch_route(r,1.6)
    require(not r["instance"] and all(row[1:5]==["PCM","48000","HDMI_PORT1","1"] and
            row[7:10]==["0","On","0"] for row in r["rows"][-5:]),"stock PCM")
'''+change[change.index('    rd,wr=os.pipe()'):]
        x=("\ndef choices("+source("setting_read.py").split("def choices(")[1].split("def sound_snapshot(")[0]+
           source("setting_trip_tv.py").split("def sound_trip(")[0]+trip+"\n"+x)
    else:
        x=build(codec,path).decode()
        if path!="listen":
            x=x.replace("watch_route(r,20)","watch_route(r,32)")
    x=source("renew_outputs_tv.py")+"\n"+x.replace('        row=selected_audio()',
          '        r.setdefault("ports_seen",[]).append(output_ports())\n        row=selected_audio()')
    check("ports_seen" in x and x.count("setSystemSettings")==int(path!="listen") and
          all("rmmod" not in s or 'os.access("/sbin/rmmod",os.X_OK)' in s for s in x.splitlines()) and
          not any(k in x for k in ("service_update(","updateEdid","setConfigs","invoke_package")),"observer scope")
    compile(x,"<settings only>","exec")
    return x.encode()

def run(pipe,pin,tag,codec,path,session=None):
    check(re.fullmatch("renew-[a-z0-9-]+",tag) and path in ("listen","optical","auto"),"probe")
    if session:
        from renew_resident import prepare
        check(codec in ("DTS","DTS_HD") and re.fullmatch("auto[0-9]+",session),"owner")
        b,_=prepare()
        f=OUT/("fed-"+session+".active")
        check(f.read_text()==checked(b) and not f.with_suffix(".fault").exists() and
              not f.with_suffix(".stop").exists(),"supervisor")
        from renew_source import automatic_player
    else:check(codec=="PCM","stock only")
    data=passive(codec,path)
    original.probe(pipe,pin,tag,codec,path,session,observer=data,
                   player_factory=automatic_player if session else program)
if __name__=="__main__":run(*sys.argv[1:])
