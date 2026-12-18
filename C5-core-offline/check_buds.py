"""Replay the real Bluetooth control with the same supervisor code as the on-device session."""
from buds_owner import assemble_buds,control,check,get,PROFILES
from buds_probe import monitor,player
from check_options import simulate,TESTS
from verify_options import normal
from verify_fedora import STOCK

def check_buds():
    t=control()
    b,ref=assemble_buds()
    tests=dict(TESTS,buds=("soundOutput","external_arc","bt_soundbar"))
    for case in ("normal","restored","interrupted","unstable","acceptance"):
        simulate(b.decode("ascii"),"buds","bt",case,recording=t,
                 profiles=dict(PROFILES,buds=PROFILES["speaker"]),tests=tests)
        print(case,"passed")
    for key in ("DTS","DTS_HD"):
        print(key,len(monitor(key)),len(player(key)))
    before,after=[normal(get("buds-"+tag)) for tag in ("pre","ready")]
    for k in ("menu","profile","services","cache","ports","edid","front","absent"):
        check(before[k]==after[k],"baseline "+k)
    check(all(before[k]==ref[k] for k in ("profile","services","menu")) and before["cache"][0]==ref["cache"][0]
          and get("fedora-buds-pre")["digest"]==STOCK,"baseline")
    print("Restored reference and module inputs match.",len(b))
if __name__=="__main__":check_buds()
