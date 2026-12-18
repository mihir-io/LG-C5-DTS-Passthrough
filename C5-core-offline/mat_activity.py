"""For the MAT comparison only, reconcile a stale Android player against its mixer track."""
from core_peer import status as summary,shell,nhk as return_nhk
from switch_onn import sample as raw_sample
import re

def inactive_track(n):
    if not n:return False
    data=shell("""pidof org.xbmc.kodi.fel || true
echo :players:
dumpsys audio | grep -E 'AudioPlaybackConfiguration .*state:started' || true
echo :actual:
dumpsys media.audio_flinger | grep -E '^[[:space:]]*([A-Za-z]+[[:space:]]+)?[0-9]+[[:space:]]+(yes|no)[[:space:]]+[0-9]+' || true""").replace("\r","")
    pid,rest=data.split(":players:",1)
    pid=pid.strip()
    apps,mixer=rest.split(":actual:",1)
    if not pid.isdigit():return False
    ids=re.findall(r"u/pid:\d+/(\d+) state:started",apps)
    if len(ids)!=n or ids.count(pid)!=1:return False
    rows=re.findall(r"(?m)^[ \t]*(?:[A-Za-z]+\s+)?\d+\s+(yes|no)\s+(\d+)\s+\d+\s+\d+\s+\w\s+0x[0-9a-fA-F]+\s+\w+\s+\w+\s+\d+\s+\d+\s+\d+\s+\d+\s+\S+\s+\S+\s+\S+\s+\S+\s+\w+\s+\d+\s+(\d+)\s+",mixer)
    # Only a unique, inactive track with zero queued frames can be excluded.
    return ([(active,ready) for active,p,ready in rows if p==pid]==[("no","0")]
            and sorted(p for active,p,_ in rows if active=="yes")==sorted(p for p in ids if p!=pid))

def status():
    s=summary()
    if inactive_track(s["started"]):s["started"]-=1
    return s

def sample():
    s=raw_sample()
    n=s["active"]
    if inactive_track(n):
        s["raw_started"]=n
        s["inactive_empty_track"]=True
        s["active"]=n-1
    return s

def nhk():
    return_nhk()
    return status()
