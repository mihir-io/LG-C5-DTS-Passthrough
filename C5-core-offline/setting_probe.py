"""Read the TV's own sound properties. No changes to the sound settings."""
from core_peer import source,ssh,sys,subprocess
from core_peer import check,json,stamp
from cue_video import OUT
import re
if __name__=="__main__":
    p=source('vlc_observe.py').split('def audio_log(')[0]+source('setting_read.py')
    if sys.argv[3:]==["menu"]:
        subprocess.run(ssh(*sys.argv[1:3]),input=(p+"\nshow_menu()\n").encode(),timeout=18,check=True)
    else:
        name=sys.argv[3]
        check(re.fullmatch("route-[a-z0-9-]{2,26}",name),"snapshot id")
        code=p+"\nprint(json.dumps(sound_snapshot()))\n"
        snap=json.loads(subprocess.check_output(ssh(*sys.argv[1:3]),input=code.encode(),timeout=12))
        snap["utc"]=stamp()
        print(snap)
        with (OUT/(name+".json")).open("x") as fp:json.dump(snap,fp,indent=2)
