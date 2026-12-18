"""PC host for the C5 card rehearsal and the separate attended audit.
Imports do no I/O. Rehearsal excludes both upstream artifacts and their caller.
"""
import base64
from datetime import datetime,timezone
import json
import subprocess
import sys
import zlib
from pcm_interrupt import ssh,source
from firmware import HERE
sys.path.insert(0,str(HERE/".cache"/"py"))
from card_target import (AUDIO_FILE,CLI_FILE,NATIVE,ROOT,BUILD,
                         inspect,read,pinned,check)

def literal(data):
    return "zlib.decompress(base64.b64decode(%r))"%base64.b64encode(zlib.compress(data,6))

def bundle(*,audit=False):
    inspect()
    reader=pinned(BUILD,"c5-card",NATIVE)
    check(read("manifest.json")["callbacks"]==["card_mute",None,"card_route",None,"card_stop",
                     None,"card_query",None,None],"reader capability")
    script=source("card_session.py")
    args=literal(reader)
    if audit:
        cli=pinned(ROOT,"audio-control.txt",CLI_FILE)
        audio=pinned(ROOT,"earc-audio.elf-data",AUDIO_FILE)
        args+=",("+literal(cli)+","+literal(audio)+")"
    else:
        # The rehearsal is incapable of loading a module, even on error.
        script=script[:script.index("def audit_once(")]+script[script.index("def supervised_card("):]
        script=script.replace('r["audit"]=audit_once(root,package,base)','raise ValueError("no package")')
        check("audit_once" not in script and "/bin/sh" not in script and ".ko" not in script,
              "rehearsal separation")
    text="".join(source(k) for k in ("pcm_observe.py","pcm_window.py","card_stock.py","card_return.py"))+script
    check("cset" not in text and "insmod" not in text and "rmmod" not in text,"unexpected control")
    text+="\nimport zlib,base64\nprint(json.dumps(supervised_card("+args+")))\n"
    compile(text,"<stdin>","exec")
    return text.encode("ascii")

def confirm(r,audit):
    check(r["audit_requested"] is audit and r["audit_attempted"] is audit and
          r["ready_for_dts"] is False and r["removed"] and r["baseline_back"] and
          len(r["after"])==3 and not r["errors"],"supervised postcheck")
    if audit:check(r["audit"]["self_exit_reported"],"missing audit")
    else:check("audit" not in r and r["taint_before"]==r["taint_after"],"unexpected diagnostic")

def run(pipe,pin,request):
    if request in ("confirm-rehearsal","confirm-audit"):
        return fresh_check(pipe,pin,request.split("-")[1])
    check(request in ("rehearse","attended-pcm-audit"),"unknown action")
    audit=request=="attended-pcm-audit"
    if audit:
        # No test on a changed target or before verification of the rehearsal.
        from verify_card import saved
        saved()
    code=bundle(audit=audit)
    conn=ssh(pipe,pin)
    r=json.loads(subprocess.check_output(conn,input=code,timeout=45))
    r["read_utc"]=datetime.now(timezone.utc).isoformat()
    name="audit" if audit else "rehearsal"
    def save():
        (BUILD/(name+".json")).write_text(json.dumps(r,indent=2)+"\n")
    save()
    print({k:v for k,v in r.items() if k not in ("native_before","native_after","after","baseline")})
    confirm(r,audit)
    return r

def fresh_check(pipe,pin,name):
    # Each SSH connection consumes its own single-use credential pipe.
    # This entry cannot call the diagnostic or replay it after interruption.
    check(name in ("audit","rehearsal"),"wrong record")
    conn=ssh(pipe,pin)
    r=read(name+".json")
    post=(source("pcm_observe.py")+source("card_stock.py")+
      "\nsystem_check()\nrequire(audio_absent(),'driver present')\nprint(json.dumps(snapshot()))\n")
    row=json.loads(subprocess.check_output(conn,input=post.encode("ascii"),timeout=9))
    from pcm_window import compare
    compare(r["baseline"],row,0)
    r["fresh"]=row
    r["fresh_utc"]=datetime.now(timezone.utc).isoformat()
    (BUILD/(name+".json")).write_text(json.dumps(r,indent=2)+"\n")
    confirm(r,name=="audit")
    print(name,"independent PCM confirmation",row["pcm"],row["underflow"])
    return r
if __name__=="__main__":
    if len(sys.argv)==1:
        print("Offline validation only, stream lengths",len(bundle()),len(bundle(audit=True)))
    elif len(sys.argv)==4:
        run(*sys.argv[1:])
    else:
        raise SystemExit("expected offline invocation or private SSH transport and action")
