"""Temporarily stage the verified long DTS core sync video, skipping ADB reverse."""
import re,subprocess,sys,json
from vlc_package import OUT,loop_assets,LOOP_PIN,check
from core_peer import shell,ADB,stamp
from onn_clips import DIR
from advert_read import OUT as RECORD
PREFIX="C5-Core-Roundtrip-"
def filename(label):
    check(re.fullmatch("eim-[0-9]{2}",label),"session")
    return DIR+"/"+PREFIX+label+".mkv"
def verify(label):
    p=filename(label)
    check(shell("realpath "+p)==p and shell("sha256sum "+p).split()[0]==LOOP_PIN,"Onn file changed")
    return p
def stage(label):
    loop_assets()
    p=filename(label)
    rec=RECORD/("local-"+label+".json")
    check(not rec.exists() and shell("realpath "+DIR)==DIR and shell("test ! -e "+p+" && echo absent")=="absent","nonempty destination")
    subprocess.run(ADB+["push",str(OUT/"C5-DTS-Loop.mkv"),p],timeout=65,check=True)
    verify(label)
    with rec.open("x") as f:json.dump(dict(start=stamp(),path=p,hash=LOOP_PIN),f)
def clear(label):
    rec=RECORD/("local-"+label+".json")
    r=json.loads(rec.read_text())
    p=verify(label)
    check(r["path"]==p and r["hash"]==LOOP_PIN and not r.get("removed"),"no such owned file")
    check(shell("rm "+p+" && test ! -e "+p+" && echo removed")=="removed","cleanup")
    r["removed"]=stamp()
    rec.write_text(json.dumps(r,indent=2))
    print("Removed verified temporary clip.")
if __name__=="__main__":{"stage":stage,"clear":clear}[sys.argv[1]](sys.argv[2])
