"""Only the original verified sync file goes to Movies. No player launch."""
from onn_clips import ROOT,OUT,DIR,checked,shell,subprocess,stamp,check,ADB,json
import time
NAME="C5-DTS-HD-MA-Sync.mkv"
PIN="5532898b9aef4d54653b8a311748b604d27bece87ba7426b828cb058f0fcd608"
MEDIA={NAME:PIN}
DEST=DIR+"/"+NAME
def plex_idle(state):
    return (state==dict(app="other",started=0,mode="3",formats="5,6,14") and
        "com.plexapp.android/" in shell("dumpsys window | grep mCurrentFocus="))
def local_check():
    report=json.loads((OUT/"ma.json").read_text())
    src=ROOT/"Test videos"/NAME
    check(report["sha256"]==PIN==checked(src.read_bytes()) and report["audio"]["profile"]=="DTS-HD MA"
          and report["source_pcm_sha256"]==report["lossless_pcm_sha256"]!=report["core_pcm_sha256"]
          and report["hbr_bursts"]==report["packet_count"]==1500 and max(map(abs,report["first_onset_ms"]))<1,
          "HD clip")
    return src
def verify_files():
    local_check()
    check(shell("sha256sum "+DEST).split()[0]==PIN,"MA copy")
def publish():
    p=ROOT/"Test videos"/NAME
    if not p.exists():
        video=(OUT/NAME).read_bytes()
        check(checked(video)==PIN,"source changed")
        with p.open("xb") as dst:dst.write(video)
    src=local_check()
    check(shell("realpath "+DIR)==DIR,"unexpected directory")
    exists=shell("if test -e "+DEST+"; then sha256sum "+DEST+"; else echo NEW; fi").split()[0]
    if exists=="NEW":
        subprocess.run(ADB+["push",str(src),DEST],timeout=12,check=True,stdout=subprocess.PIPE)
    else:check(exists==PIN,"different clip in place")
    verify_files()
    shell("am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file://"+DEST)
    for _ in range(6):
        time.sleep(.45)
        q=shell('content query --uri content://media/external/video/media --projection _id:_display_name:duration:relative_path --where "relative_path=\'Movies/C5-Sync/\' AND _display_name=\''+NAME+'\'"')
        if "duration=22000" in q:break
    check("duration=22000" in q and NAME in q,"media indexing")
    print(q)
    (OUT/"onn-ma.json").write_text(json.dumps(dict(utc=stamp(),file=DEST,sha256=PIN,index=q),indent=2)+"\n")
if __name__=="__main__":publish()
