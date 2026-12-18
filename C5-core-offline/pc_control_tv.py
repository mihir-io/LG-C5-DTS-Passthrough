"""Use the C5's HDMI PC assignment, preserving all inputs and the device icon database."""
def pc_map():
    reply=sound_call("getSystemSettings",dict(category="other",keys=["hdmiPcMode"]))
    require(reply.get("returnValue"),"HDMI PC read")
    value=reply["settings"]["hdmiPcMode"]
    mapping=json.loads(value)
    require(type(mapping.get("hdmi3")) is bool and dict(mapping,hdmi3=False)==json.loads(PC_ORIGINAL),
            "other PC ports changed")
    return value,mapping

def d_status():
    return pc_map()[1]["hdmi3"]

def d_value(v):
    return v["pc"]["hdmi3"]

def d_pre(v):
    value,p=pc_map()
    require(value==PC_ORIGINAL and p["hdmi3"] is False and v["icon"]==DISPLAY_ICON,"PC baseline")
    desc=sound_call("getSystemSettingDesc",dict(category="other",keys=["hdmiPcMode"]))
    item,=desc["results"]
    require(item["key"]=="hdmiPcMode" and item["ui"]["active"] and item["dimension"]==[],"PC selector")
    return item["ui"]

def d_write(value):
    require(type(value) is bool and DISPLAY_KEY=="hdmiPcMode","invalid PC value")
    current,ports=pc_map()
    if value==ports["hdmi3"]:return True
    if value:require(foreground()==LG3 and current==PC_ORIGINAL,"inactive input")
    payload=json.dumps(dict(ports,hdmi3=True),separators=(",",":")) if value else PC_ORIGINAL
    reply=sound_luna("setSystemSettings",dict(category="other",settings={"hdmiPcMode":payload}))
    return reply.get("returnValue") is True
