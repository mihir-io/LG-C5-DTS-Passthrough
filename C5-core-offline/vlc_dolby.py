"""One temporary local Dolby Digital video to VLC on the paired Onn.
The C5 reports only passive driver fields and selected audio logs."""
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import time,subprocess,secrets,threading,json,re,sys,queue
from core_peer import ROOT,BASE,ADB,status,shell,check,source,checked,ssh,start,stamp,nhk
from cue_video import OUT
from live_core import safe_input
from core_peer import LINK
VIDEO=OUT/"C5-Dolby-Digital.mkv"
PIN="7c33167ccaa32010c94f2bcf1b23bb1861765e6cc2b94d5cfe7b3e7ed7048386"
PKG="org.videolan.vlc"
def adb(*args):
    return subprocess.check_output(ADB+list(args),timeout=7).decode().strip()
def focused():
    x=shell("dumpsys window | grep mCurrentFocus=")
    return "vlc" if PKG in x else "NHK" if "jp.or.nhk.nhkworld.tv" in x else "home" if "com.spocky.projengmenu" in x else "other"
def endpoint(buf,report,filename="Dolby-Digital.mkv"):
    check(filename in ("Dolby-Digital.mkv","DTS-Core.mkv","DTS-Sync.mkv","DTS-Loop.mkv"),"clip")
    token="/"+secrets.token_hex(12)+"/"+filename
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_HEAD(self):self.serve(False)
        def do_GET(self):self.serve(True)
        def serve(self,send):
            if self.path!=token:return self.send_error(404)
            first,last=0,len(buf)-1
            hdr=self.headers.get("Range")
            if hdr:
                m=re.fullmatch(r"bytes=(\d+)-(\d*)",hdr)
                if not m:return self.send_error(416)
                first=int(m[1])
                if m[2]:last=min(last,int(m[2]))
                if first>last:return self.send_error(416)
            self.send_response(206 if hdr else 200)
            self.send_header("Content-Type","video/x-matroska")
            self.send_header("Accept-Ranges","bytes")
            self.send_header("Content-Length",str(last-first+1))
            self.send_header("Cache-Control","no-store")
            if hdr:self.send_header("Content-Range","bytes %d-%d/%d"%(first,last,len(buf)))
            self.end_headers()
            if send:
                report["requests"].append([first,last,stamp()])
                try:self.wfile.write(buf[first:last+1])
                except (OSError,ConnectionError):pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server,token

def run(pipe,pin,mode):
    check(re.fullmatch("pre|post|run-[0-9]{2}",mode),"mode")
    live=mode.startswith("run-")
    dest=OUT/("vlc-"+mode+".json")
    if live:check(not dest.exists(),"unique run")
    buf=VIDEO.read_bytes()
    check(checked(buf)==PIN,"video pin")
    script=source("vlc_observe.py")
    check(not any(n in script for n in ("/proc/aaudio","amixer","cset","systemctl","setConfigs")),"scope")
    tv=start(ssh(pipe,pin))
    rec=dict(start=stamp(),video=PIN,monitor=checked(script.encode()),requests=[],log=[],sample=[],focus=[])
    server=port=None
    launched=False
    def capture():
        for line in tv.stdout:
            k,v=json.loads(line)
            if k=="base":rec[k]=v
            else:rec[k].append(v)
    try:
        rec["original"]=status()
        check(rec["original"]==BASE and safe_input()==LINK,"source not ready")
        if live:
            pre=json.loads((OUT/"vlc-pre.json").read_text())
            check(pre["base"] and pre["monitor"]==rec["monitor"],"preflight")
            server,url=endpoint(buf,rec)
            port=adb("reverse","--no-rebind","tcp:0","tcp:"+str(server.server_port))
            check(port.isdigit() and int(port)>1023,"no reverse endpoint")
        tv.stdin.write((script+"\nwatch("+str(live)+")\n").encode("ascii"))
        tv.stdin.close()
        thread=threading.Thread(target=capture,daemon=True)
        thread.start()
        for _ in range(64):
            if "base" in rec or tv.poll() is not None:break
            time.sleep(.1)
        check("base" in rec,"no baseline")
        if live:
            print("WATCH",stamp(),flush=True)
            time.sleep(4.5)
            check(status()==BASE and safe_input()==LINK,"source changed")
            launched=True
            shell("input keyevent KEYCODE_HOME")
            time.sleep(.7)
            check(focused()=="home","source busy")
            rec["launch"]=stamp()
            msg=shell("am start -a android.intent.action.VIEW -t video/x-matroska -p "+PKG+
                      " -d http://127.0.0.1:"+port+url)
            check("Error" not in msg,"VLC launch")
            then=time.monotonic()
            active=False
            while time.monotonic()-then<27:
                time.sleep(.85)
                app=focused()
                seconds=round(time.monotonic()-then,1)
                rec["focus"].append([seconds,app])
                if app=="vlc":active=True
                if active and app in ("NHK","home") and seconds>4:break
                if not rec["requests"] and seconds>9:break
            print("VLC",rec["focus"][-1:],"requests",len(rec["requests"]),flush=True)
    except Exception as e:
        rec["error"]=type(e).__name__+" "+str(e).split("http://")[0][:80]
    finally:
        if launched:
            try:
                cur=focused()
                if cur=="vlc":
                    shell("input keyevent KEYCODE_BACK")
                    time.sleep(.55)
                    cur=focused()
                if cur=="vlc":
                    shell("input keyevent KEYCODE_HOME")
                    time.sleep(.55)
                rec["after"]=nhk()
            except Exception as e:rec["app_error"]=str(e)[:100]
        if port and port.isdigit():
            try:adb("reverse","--remove","tcp:"+port);rec["removed"]=True
            except Exception:rec["removed"]=False
        if server:server.shutdown();server.server_close()
        if not tv.stdin.closed:tv.stdin.close()
        try:
            rec["tv_exit"]=tv.wait(timeout=13 if launched else 5)
            thread.join(1)
            err=tv.stderr.read()
            if err:rec["tv_err"]=err.decode("ascii","replace")[-230:]
        except subprocess.TimeoutExpired:rec["tv_timeout"]=True
        except UnboundLocalError:pass
        rec["end"]=stamp()
        dest.write_text(json.dumps(rec,separators=(",",":"))+"\n")
        print({k:v for k,v in rec.items() if k not in ("log","sample","focus","requests","monitor","video")})
        print(len(rec["sample"]),"samples",sorted(set(x[1] for x in rec["sample"])),rec["log"][-8:])
        check(not rec.get("error") and not rec.get("tv_err") and rec.get("tv_exit")==0,"status incomplete")
if __name__=="__main__":run(*sys.argv[1:])
