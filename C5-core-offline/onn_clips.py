"""Publish only the two verified sync fixtures in the Onn's Movies folder."""
from core_peer import json,re,subprocess,ROOT,ADB,checked,check,shell,stamp
from vlc_package import sync_assets,SYNC_PIN,OUT
DIR="/storage/emulated/0/Movies/C5-Sync"
DOLBY_PIN="e78a859907a30299032b3c34aeefc03124b9e48156dc88c23194e98857ad54dd"
MEDIA={"C5-DTS-Sync.mkv":SYNC_PIN,"C5-Dolby-Digital-Sync.mkv":DOLBY_PIN}
def verify_files():
    for name,pin in MEDIA.items():
        check(shell("sha256sum "+DIR+"/"+name).split()[0]==pin,"copy mismatch "+name)
def perms():
    return shell("dumpsys package org.videolan.vlc | grep -E '(READ_MEDIA_VIDEO|MANAGE_EXTERNAL_STORAGE|READ_EXTERNAL_STORAGE): granted=' | cut -d, -f1 | head -n 6")
def publish():
    sync_assets()
    meta=[json.loads((OUT/(k+".json")).read_text()) for k in ("sync","sync-ac3")]
    check(all(meta[0][k]==meta[1][k] for k in ("frames","peak_s16","flash_frames","flash_seconds",
            "marker_samples","titles","onset_residual_samples","duration","sample_rate")),"different timing")
    files={}
    for name,pin in MEDIA.items():
        f=ROOT/"Test videos"/name
        b=(OUT/name).read_bytes()
        check(checked(b)==pin,"incorrect PC video")
        if not f.exists():
            with f.open("xb") as dst:dst.write(b)
        check(checked(f.read_bytes())==pin,"existing video differs")
        files[name]=f
    shell("mkdir -p "+DIR)
    check(shell("realpath "+DIR)==DIR,"unexpected folder")
    for name,f in files.items():
        dest=DIR+"/"+name
        result=shell("if test -e "+dest+"; then sha256sum "+dest+"; else echo NEW; fi").split()[0]
        if result=="NEW":
            subprocess.run(ADB+["push",str(f),dest],timeout=14,check=True,stdout=subprocess.PIPE)
        else:check(result==MEDIA[name],"existing Onn video differs")
    verify_files()
    print("Both hashes match")
    for name in MEDIA:
        print(shell("am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file://"+DIR+"/"+name).splitlines()[-1])
    print(perms())
    (OUT/"onn-files.json").write_text(json.dumps(dict(time=stamp(),folder=DIR,files=MEDIA),indent=2)+"\n")
if __name__=="__main__":publish()
