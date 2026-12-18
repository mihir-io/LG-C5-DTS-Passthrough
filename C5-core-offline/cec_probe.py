"""Run a monitored SIMPLINK toggle from HDMI 3, with a separate temporary rollback process."""
from option_probe import observer, probe, checked, source, once, sys, re, OUT, program, check

def cec_observer(codec):
    b=once(observer(codec,"speaker").decode("ascii"),"PATH='speaker'","PATH='cec'")
    b=b[:b.index("def option_child(")]+source("cec_trip_tv.py")+"\n"+b[b.index("def change_and_return("):]
    b=once(b,"    old=r[\"options_before\"]=option_values()",'''    require(read_cec()==["on","on"],"unexpected CEC configuration")
    old=r["options_before"]=option_values()''')
    b=once(b,'    r["options_after"]=option_values()','''    r["cec_after"]=read_cec()
    r["options_after"]=option_values()''')
    check(b.count("setSystemSettings")==2 and b.count("cec_write(")==3 and
          not any(x in b for x in ("updateEdid","setConfigs","reboot",'"restart"')),"CEC control scope")
    compile(b,"<CEC observation>","exec")
    return b.encode("ascii")

def main(pipe,pin,tag,codec,session=None):
    check(re.fullmatch("opt-cec[0-9]+",tag) and (codec=="PCM")== (session is None),"CEC control")
    player=program
    if session:
        from option_resident import phased as prepare,source_for
        f=OUT/("fed-"+session+".active")
        check(re.fullmatch("auto[0-9]+",session) and f.read_text()==checked(prepare()[0]) and
              not f.with_suffix(".stop").exists() and not f.with_suffix(".fault").exists(),"owner")
        player=lambda fmt:source_for(fmt,"speaker")
    probe(pipe,pin,tag,codec,"cec",session,observer=cec_observer(codec),player_factory=player)

if __name__=="__main__":main(*sys.argv[1:])
