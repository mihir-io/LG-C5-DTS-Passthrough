"""Finite HDMI 3 sync display. Only the Fedora process imports Qt."""
import sysconfig
for name in ("platlib","purelib"):
    directory=sysconfig.get_path(name).replace("/usr/local/","/usr/")
    if directory.startswith(("/usr/lib64/python","/usr/lib/python")):
        sys.path.append(directory)
os.environ.update(XDG_RUNTIME_DIR="/run/user/"+str(os.getuid()),
                  WAYLAND_DISPLAY="wayland-1",QT_QPA_PLATFORM="wayland")
from PySide6.QtCore import Qt,QRectF
from PySide6.QtGui import QPainter,QColor,QFont
from PySide6.QtWidgets import QApplication,QWidget

NAMES=("High ping","Low knock","Double tick","Rising chirp","Bell chord",
       "Falling chirp","Triple tap","Short buzz")
MARKS=tuple(144000+72000*i for i in range(8))
CHANNELS=globals().get("CHANNEL_CUES")
if CHANNELS:
    NAMES,MARKS=CHANNELS


class Ruler(QWidget):
    def __init__(self,app):
        super().__init__()
        self.app=app
        self.at=-1
        self.flashes=[]
        self.last_frame=None
        self.setWindowTitle("C5 audio sync")
        self.setCursor(Qt.BlankCursor)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        screens=[s for s in app.screens() if s.name()=="HDMI-A-1"]
        must(len(screens)==1 and screens[0].refreshRate()>=50,"C5 display unavailable")
        self.setScreen(screens[0])
        self.showFullScreen()
        deadline=time.monotonic()+1.35
        while not self.windowHandle().isExposed() and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.004)
        must(self.windowHandle().isExposed() and self.screen().name()=="HDMI-A-1","no visible slate")

    def present(self,position):
        frame=position//400
        if frame!=self.last_frame:
            self.at=position
            self.last_frame=frame
            self.update()
        self.app.processEvents()
        must(self.isVisible() and self.screen().name()=="HDMI-A-1","slate closed")

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.scale(self.width()/1920,self.height()/1080)
            p.setRenderHint(QPainter.Antialiasing)
            white="#f5f6fa"
            blue="#78d8f5"
            gray="#99adc5"
            bright="#ffcf73"
            def rect(x,y,w,h,c):
                p.fillRect(QRectF(x,y,w,h),QColor(c))
            def text(x,y,w,h,label,size,c,heavy=False):
                font=QFont("DejaVu Sans")
                font.setPixelSize(size)
                font.setBold(heavy)
                p.setFont(font)
                p.setPen(QColor(c))
                p.drawText(QRectF(x,y,w,h),Qt.AlignCenter,label)
            at=self.at
            k=min(range(len(MARKS)),key=lambda i:abs(MARKS[i]-at))
            diff=at-MARKS[k]
            ms=diff/48.0
            flash=0<=diff<4800
            if flash and len(self.flashes)==k:
                self.flashes.append(round(ms,2))
            rect(0,0,1920,1080,"#081728")
            if CHANNELS:
                playing=0<=diff<(47000 if k==5 else 24000)
                complete=k==5 and diff>51000
                caption="DTS CORE     /     ARC     /     5.1" if AUDIBLE else "SILENT DISPLAY CHECK"
                text(0,38,1920,64,caption,34,blue,True)
                text(0,112,1920,96,"Complete" if complete else
                     "%d of 6     %s"%(k+1,NAMES[k]),65,white,True)
                rect(448,274,1024,5,gray)
                text(0,282,1920,64,"TV",30,gray,True)
                for i,(x,y) in enumerate(((458,414),(960,414),(1462,414),
                                          (1462,808),(458,808),(960,808))):
                    selected=i==k and not complete
                    fill=bright if selected and playing else blue if selected else "#163047"
                    rect(x-209,y-66,418,132,fill)
                    text(x-209,y-66,418,132,NAMES[i],39,
                         "#081728" if selected else white,True)
                text(0,543,1920,108,"Listening position",41,gray)
                text(0,940,1920,68,"Returning to NHK" if complete else
                     ("Two low pulses" if k==5 else "Two pings" if k>=3 else "One ping"),39,white)
                return
            text(0,56,1920,60,"HDMI 3     /     DTS CORE     /     ARC" if AUDIBLE else
                 "HDMI 3     /     SILENT CLOCK CHECK",34,blue,True)
            for i in range(8):
                rect(458+i*128,158,108,8,bright if i==k else blue if i<k else "#244257")
            done=diff>28000 and k==7
            text(0,204,1920,90,"COMPLETE" if done else "CUE   %02d   /   08"%(k+1),42,gray,True)
            text(0,290,1920,168,"Returning to NHK" if done else NAMES[k],104,white,True)
            rect(624,504,672,148,white if flash else "#143348")
            label="FLASH" if flash else "Ready" if ms< -450 else "Listen" if not done else "Done"
            text(624,504,672,148,label,72,"#081728" if flash else blue,True)
            for v in range(-400,401,25):
                x=960+v*1.8
                high=62 if v%100==0 else 36 if v%50==0 else 16
                rect(x-1,803-high,3,high,white if v==0 else gray)
                if v%100==0:
                    text(x-83,819,166,60,str(v) if v<=0 else "+"+str(v),36,white)
            if -420<=ms<=420:
                rect(951+ms*1.8,700,18,109,bright)
            text(0,923,1920,65,"Audio early     /     0 ms at the flash     /     Audio late",37,gray)
        finally:
            p.end()


def clock_position(row):
    match=re.search(r"(?m)^hw_ptr\s*:\s*(\d+)",row)
    must(match and "RUNNING" in row,"HDMI clock unavailable")
    return int(match[1])


def play_clocked(cmd,raw,want):
    app=QApplication(["C5Sync"])
    ui=Ruler(app)
    device()
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    stop=threading.Event()
    ready=threading.Event()
    progress=[0,None]
    def pump():
        try:
            # Track every frame queued before the first IEC burst.
            lead=0
            while not stop.is_set() and not ready.is_set():
                p.stdin.write(bytes(6144))
                lead+=1536
            progress[1]=lead
            for i in range(0,len(raw),6144):
                if stop.is_set():break
                p.stdin.write(raw[i:i+6144])
                progress[0]+=1
            # Continue valid quiet frames until release. Never loop the tones.
            while not stop.is_set():
                p.stdin.write(raw[:6144])
                progress[0]+=1
        except BrokenPipeError:
            pass
        finally:
            try:p.stdin.close()
            except OSError:pass
    th=threading.Thread(target=pump,daemon=True)
    th.start()
    try:
        deadline=time.monotonic()+2
        while "RUNNING" not in read_pcm("status"):
            must(time.monotonic()<deadline and p.poll() is None,"ALSA unavailable")
            app.processEvents()
            time.sleep(.01)
        spec=read_pcm("hw_params")
        def live():
            status=read_pcm("status")
            return bool(re.search(r"owner_pid\s*:\s*"+str(p.pid)+r"\b",status)
                        and "RUNNING" in status and p.poll() is None and aes()==want)
        must(live() and "format: S16_LE" in spec and "channels: 2" in spec and
             "rate: 48000 " in spec and link()==EDID,"playback readback")
        must(clock_position(read_pcm("status"))<48000,"unexpected initial clock")
        ready.set()
        start=time.monotonic()
        deadline=start+6
        msg("ready",[CODEC,p.pid,spec.splitlines(),aes(),link(),PIN])
        last=-1
        next_report=start
        while time.monotonic()<min(deadline,start+30):
            if select.select([0],[],[],.003)[0]:
                if os.read(0,1)!=b"K":break
                deadline=time.monotonic()+5
            lead=progress[1]
            if lead is None:continue
            count=clock_position(read_pcm("status"))
            must(count>=last,"non-monotone HDMI clock")
            last=count
            ui.present(count-lead)
            if time.monotonic()>=next_report:
                next_report=time.monotonic()+.42
                good=live()
                dig=link()
                msg("sample",[round(time.monotonic()-start,3),good,dig,progress[0],
                              count-lead,ui.flashes])
                if not good or dig!=EDID:break
    finally:
        stop.set()
        th.join(.75)
        if p.poll() is None:
            try:p.wait(timeout=1.3)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(timeout=2)
        ui.close()
        app.processEvents()
        msg("done",[p.returncode,progress[0],aes(),read_pcm("status").strip(),
                    default(),p.stderr.read().decode("ascii","replace")[-184:]])
