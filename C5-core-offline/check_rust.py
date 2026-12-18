"""Local checks for the loader, restricted cleanup and captured native sessions."""
import ast, copy, types
from verify_arc import record
from verify_bound import verify
from rust_host import assemble
from arc_live import controls,trial_program
from arc_limit import limited_profile,settings
from firmware import check

def cleanup():
    t=controls("bounded-pcm","bounded-dd")
    for experiment in ("core","switch","auto","speaker"):
        body=assemble(trial_program(t,True,limited_profile(t,both=experiment!="core"),
            switching=experiment=="switch",experiment=experiment),experiment)
        module=ast.parse(body)
        fn,=[node for node in module.body if getattr(node,"name","")=="rs_stock_return"]
        calls=[]
        scope=settings(t)
        s=record("post-rust-speaker01")["tv"]
        scope.update(arc_snapshot=lambda:s,arc_link=lambda x,p:check(p==1,"source"),
            audio_absent=lambda:True,ORIGINAL="TrueHD",links_of=lambda x:scope["LINKS"],
            require=check,lg_app=lambda op,p:calls.append((op,p)) or {"ok":True},
            arc_back=lambda:calls.append(("launch",1)),time=types.SimpleNamespace(sleep=lambda v:None))
        exec(compile(ast.Module(body=[fn],type_ignores=[]),"<cleanup>","exec"),scope)
        q=dict(restore_ports=[3])
        scope["rs_stock_return"](q)
        check(q.get("stock_refresh") and calls==[("launch",3),("launch",1)],"lost cleanup")
        calls.clear()
        s=copy.deepcopy(s)
        s["controls"]=scope["BASELINE"]["controls"]
        scope["rs_stock_return"](dict(restore_ports=[3]))
        s["controls"]=record("post-rust-speaker01")["tv"]["controls"]
        s["controls"]["data"][1]["sads"]="unknown"
        scope["rs_stock_return"](dict(restore_ports=[3]))
        check(not calls,"extra stock selection")
        print("verified",experiment)

if __name__=="__main__":
    import sys
    cleanup()
    for tag in sys.argv[1:]:
        result=verify(tag)
        t=record(tag)["tv"]
        trace=t["rust"]
        check(trace["exit"]==0 and trace["events"][-1][2]["action"]=="release","Rust completion")
        print(tag,trace["pin"][:12],trace["calls"],t["cleanup"],
            result.get("recovery",{}).get("back",result.get("settings")))
