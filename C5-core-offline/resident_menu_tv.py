"""Read webOS menu state independently during the input-only test.
The main sampler still checks output mute, eARC, counters and driver identity
on each pass. An unconfirmed or changed route cannot renew indefinitely.
"""
import threading

def menu_result():
    keys=["soundOutput","soundOutputDigital","eArcSupport"]
    reply=sound_call("getSystemSettings",{"category":"sound","keys":keys})
    require(reply.get("returnValue") is True,"settings read failed")
    menu=[reply.get("settings",{}).get(k) for k in keys]
    at=CLOCK()
    return (at,menu,selected_port())

def menu_query(result):
    try:
        try:
            result["value"]=menu_result()
        except json.JSONDecodeError:
            # A blank settings reply was observed during one input launch.
            # A single retry shares the same deadline. Never synthesize a reply.
            result["retried"]=True
            result["value"]=menu_result()
    except Exception as e:
        result["error"]=type(e).__name__

def menu_store(st,data,result,now):
    require("value" in result,"menu read failed "+result.get("error",""))
    at,menu,port=result["value"]
    require(0<=now-at<4000000 and menu[0]=="external_arc" and menu[2]=="on" and
            menu[1] in ("passThrough","auto") and port in ("1","2","3"),"unexpected input or menu")
    st.update(menu_at=at,menu=menu,selected=port)
    data.setdefault("settings",[]).append([at,now,port,menu[1],bool(result.get("retried"))])

def menu_sample(st,data,row,changed):
    require(row[8:10]==["On","0"],"eARC or output mute changed")
    if "menu" not in st:
        # Before playback, establish a confirmed starting point.
        initial={}
        menu_query(initial)
        menu_store(st,data,initial,CLOCK())
        return
    if changed:st["refresh"]=True
    if "query" in st:
        worker,result=st["query"]
        if not worker.is_alive():
            worker.join()
            del st["query"]
            menu_store(st,data,result,CLOCK())
    now=CLOCK()
    age=now-st["menu_at"]
    # Two 1.6 s calls plus process and foreground overhead share one
    # four-second limit from dispatch. Only the one in-flight retry gets
    # credit for the polling interval before dispatch. No lease is extended.
    retry="query" in st and st["query"][1].get("retried")
    limit=min(st["issued"]+4000000,st["menu_at"]+5000000) if retry else st["menu_at"]+4000000
    require(0<=age and now<limit,"stale menu")
    period=650000 if st["selected"] in ("2","3") else 1200000
    if "query" not in st and (st.pop("refresh",False) or age>=period):
        result={}
        worker=threading.Thread(target=menu_query,args=(result,),daemon=True)
        st["query"]=(worker,result)
        st["issued"]=now
        worker.start()
