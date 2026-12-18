"""Send silent audio from Fedora to HDMI 3. Test only the connected paired Buds."""
from option_probe import observer
from option_resident import source_for
from fedora_probe import probe,source,check,sys,OUT,checked,program,re,get
from fedora_resident import once
from buds_manage import pinned
def monitor(codec):
    b=observer(codec,"speaker").decode("ascii")
    b=once(b,"PATH='speaker'","PATH='buds'")
    b=once(b,"TARGET=('soundOutput', 'external_arc', 'tv_speaker')","TARGET=('soundOutput', 'external_arc', 'bt_soundbar')")
    b=b[:b.index("def option_child(")]+pinned()+"\n"+source("buds_trip_tv.py")+"\n"+b[b.index("def change_and_return("):]
    b=once(b,"os.read(rd,8192)","os.read(rd,16384)")
    b=once(b,"    r[\"options_after\"]=option_values()",'''    addr,state=buds_target()
    r["headphones_after"]=[state,buds_status(addr)]
    r["options_after"]=option_values()''')
    check(b.count("setSystemSettings")==1 and b.count("/connect ")==1 and all(v not in b for v in ("updateEdid","setConfigs",
            "removePairedDevice","/disconnect","service_update(","insmod",'"restart"')),"Bluetooth scope")
    compile(b,"<C5 Bluetooth observer>","exec")
    return b.encode("ascii")
def player(c):
    return program("PCM") if c=="PCM" else source_for(c,"speaker")
def run(pipe,pin,tag,codec,session=None):
    check(re.fullmatch("bt-[a-z]+[0-9]+",tag) and ((codec=="PCM")== (not session)),"trial")
    if session:
        from buds_owner import assemble_buds
        check(re.fullmatch("auto[0-9]+",session),"owner")
        f=OUT/("fed-"+session+".active")
        check(f.read_text()==checked(assemble_buds()[0]) and not f.with_suffix(".fault").exists() and
              not f.with_suffix(".stop").exists(),"no owner")
    probe(pipe,pin,tag,codec,"buds",session,observer=monitor(codec),player_factory=player)
    t=get("fed-"+tag).get("tv",{})
    print("Tests",t.get("errors"),"BT",[(v[0]["playing"],v[1],v[2]) for ts,k,v in t.get("events",[]) if k=="bluetooth"])
    print("End",t.get("final"),t.get("headphones_after"))
    print("Profiles",[(round((z[0]-t["start"])/1e6,2),z[3][:10],z[4]) for i,z in enumerate(t.get("signal",[])) if i==0 or z[3:5]!=t["signal"][i-1][3:5]])
if __name__=="__main__":run(*sys.argv[1:])
