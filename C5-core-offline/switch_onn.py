"""Read-only Onn samples. Discard titles, metadata, service IDs and unrelated apps."""
from core_peer import shell,stamp,checked,LINK
from core_package import TRIAL_LINK
import re,time

READ=r"""dumpsys window | grep 'mCurrentFocus='
echo :player:
dumpsys media_session | grep -E 'package=|state=PlaybackState' | cut -c 1-130
echo :playing:
dumpsys audio | grep -cE 'AudioPlaybackConfiguration .*state:started' || true
echo :link:
cat /sys/class/amhdmitx/amhdmitx0/rawedid
echo :out:
dumpsys media.audio_flinger | grep -E 'Output thread |Standby:|HAL format:|Sample rate:|Channel mask:|Normal mixer raw underrun counters:' || true"""

def sample(package="com.plexapp.android"):
    if package not in ("com.plexapp.android","org.videolan.vlc"):raise ValueError("test player")
    t=time.monotonic()
    v=dict(utc=stamp())
    data=shell(READ).replace("\r","")
    front,raw=data.split(":player:",1)
    session,raw=raw.split(":playing:",1)
    active,raw=raw.split(":link:",1)
    hdmi,fl=raw.split(":out:",1)
    v["plex"]="com.plexapp.android/" in front
    if package=="org.videolan.vlc":v["vlc"]="org.videolan.vlc/" in front
    v["active"]=int(active.strip())
    v["state"]="unknown"
    for part in session.split("package=")[1:]:
        if part.startswith(package):
            m=re.search(r"state=PlaybackState \{state=(\w+).*?position=(-?\d+)",part)
            if m:v.update(state=m[1],position=int(m[2]))
            break
    try:
        link=bytes.fromhex(hdmi)
        v["hdmi"]=({LINK:"stock",TRIAL_LINK:"trial"}.get(checked(link),"different") if link else "absent")
    except ValueError:v["hdmi"]="unavailable"
    v["outputs"]=[]
    for block in fl.split("Output thread ")[1:]:
        if not re.search(r"^\s*Standby:\s*no",block,re.M):continue
        def field(pattern):
            m=re.search(pattern,block)
            return m[1] if m else "?"
        v["outputs"].append([field(r"HAL format: .*?\(AUDIO_FORMAT_([A-Z0-9_]+)\)"),
                             field(r"Sample rate:\s*(\d+)"),field(r"Channel mask:\s*(0x[\da-fA-F]+)")])
    v["ms"]=round(1000*(time.monotonic()-t))
    return v
def short(v):
    return [v.get(k) for k in ("plex","state","active","hdmi","outputs")]

if __name__=="__main__":print(sample())
