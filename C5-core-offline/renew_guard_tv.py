"""HDMI 3 optical detour. A source label alone cannot establish either output."""
def output_evidence(out,mode):
    at,opt,arc,earc=out
    if mode=="external_optical":
        return (opt[:6]==["1","1","1","0","PCM","1"] and arc[:5]==["0","0","1","PCM","1"]
                and earc==["Off","1","0"])
    if mode=="external_arc":
        return (opt[:6]==["0","0","0","1","PCM","1"] and arc[:5]==["1","1","0","PCM","1"]
                and earc==["Off","1","0"])
    return False

def pcm_event(lines,start,mode):
    last=None
    for line in lines:
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
        if not m:continue
        t=int(m[1])*1000000+int(m[2])
        if t<start:continue
        if "_cb_output_status" in line:
            if not re.search(r": (?:OPTIC|ARC) pcm 2 ch \d+ acmod 48000 Hz\.",line):return None
            last=(t,"external_optical" if ": OPTIC pcm " in line else "external_arc")
        if "eARC Output Format" in line and "eARC Output Format : 0, 48000" not in line:return None
        if "hd status codec=" in line and "accepted" in line:return None
    return last[0] if last and last[1]==mode else None

def core_input_only(st,row,menu,front,now):
    # Match the current row only. Never record an input-only reading as a lock.
    return (row[1]=="DTS" and row[2] in ("0","48000") and st.get("proof")==row[0] and
            st.get("verified_opt") and front=="3" and row[8]=="Off" and
            0<=now-st["opt_at"]<16000000 and menu[0] in ("external_optical","external_arc"))

def read_return(st,data,confirmed):
    # The menu can acknowledge ARC before the ports change over. Discard
    # the split sample. Keep the original deadline and acceptance counter.
    begin=CLOCK()
    at,new,port=confirmed
    require(st.get("verified_opt") and st.get("saw_optical") and
            st["menu"][0] in ("external_optical","external_arc") and
            new==["external_arc","passThrough","on"] and port=="3","not an optical return")
    for _ in range(10):
        if CLOCK()-begin>=430000:break
        require(statnum("hd_status_accepts")==st["opt_count"] and
                CLOCK()-st["opt_at"]<8500000,"changed activity during handover")
        snap=output_ports()
        if output_evidence(snap,"external_arc") and edid_digest(3)==FED_ORIG:
            mark=pcm_event(audio_events(),st["last_arc"],"external_arc")
            if mark:
                # The settings read that detected this edge already verified
                # HDMI 3. A second call can block through the entire interval.
                row=active_row(read_state())
                end=output_ports()
                require(output_evidence(end,"external_arc") and row[8:10]==["Off","0"],"ARC ports changed")
                require(statnum("hd_status_accepts")==st["opt_count"] and
                        edid_digest(3)==FED_ORIG,"ARC counter or EDID changed")
                require(0<=CLOCK()-at<650000,"expired ARC settings reply")
                st.update(menu=new,menu_at=at,opt_read=CLOCK(),selected=port)
                data.setdefault("resampled",[]).append([begin,at,mark,end])
                return row
        time.sleep(.032)
    raise ValueError("no confirmed ARC handover")

def joined_arc(st,data,stamp):
    # LG can select Pass-Through before sndout reports EArcOnOff=On.
    # Quarantine this interval. No input classification, writes or driver
    # lease renewal until the physical eARC return is independently proven.
    begin=CLOCK()
    require(st.get("saw_optical") and st["last_arc"]<stamp<begin-1000000 and
            st["menu"]==["external_arc","passThrough","on"] and st["selected"]=="3",
            "unconfirmed return phase")
    require(edid_digest(3)==FED_ORIG,"port changed during return")
    wait=[]
    for _ in range(45):
        s=output_ports()
        require(s[0]-begin<1900000 and s[0]-st["opt_at"]<16000000,"eARC flag deadline")
        require(s[1][:6]==["0","0","0","1","PCM","1"] and s[2][:3]==["1","1","0"] and
                s[2][3] in ("PCM","Pass-Through") and s[2][4:]==["1","0"] and
                s[3][1:]==["1","0"] and s[3][0] in ("Off","On") and
                statnum("hd_status_accepts")==st["opt_count"],"unsafe output during eARC join")
        wait.append([s[0],s[2][3],s[3][0]])
        if s[3][0]=="On":
            # While EArcOnOff is Off the ARC service can report eARC but
            # still lack the connected device type. Verify the full receiver
            # after the hardware actually joins, before leaving quarantine.
            require(receiver()==GATED["connected"],"receiver changed after eARC join")
            at,menu,port=menu_result()
            row=active_row(read_state())
            last=output_ports()
            require(menu==st["menu"] and port=="3" and row[8:10]==["On","0"] and
                    last[1][:4]==["0","0","0","1"] and last[2][:3]==["1","1","0"] and
                    last[3][0]=="On" and edid_digest(3)==FED_ORIG and
                    pcm_event(audio_events(),st["last_arc"],"external_arc")==stamp and
                    statnum("hd_status_accepts")==st["opt_count"] and
                    CLOCK()-begin<2250000 and CLOCK()-st["opt_at"]<16000000,"eARC join not proven")
            data.setdefault("joins",[]).append([begin,stamp,wait,last,st["opt_count"]])
            for k in ("opt_at","verified_opt","opt_read","opt_count"):st.pop(k)
            st.update(last_arc=row[0],menu_at=at,refresh=True)
            return row
        time.sleep(.04)
    raise ValueError("eARC flag not asserted")

def checked_route(st,data,row,changed):
    st.pop("proof",None)
    row=trip_route(st,data,row,changed)
    if "opt_at" not in st:
        st["last_arc"]=row[0]
        return row
    mode=st["menu"][0]
    require(st["selected"]=="3" and st.get("verified_opt") and "last_arc" in st,"unverified detour")
    require(st["opt_count"]==statnum("hd_status_accepts")==st["previous_detail"]["hd_status_accepts"],
            "new acceptance away from eARC")
    if row[8]=="Off" and row[1]=="DTS":
        # Observe the active output twice around the kernel callback read. A
        # menu switch between reads cannot inherit the other route's proof.
        out=output_ports()
        stamp=pcm_event(audio_events(),st["last_arc"],mode)
        again=output_ports()
        at,menu,port=menu_result()
        if (menu==["external_arc","passThrough","on"] and port=="3" and
                (mode=="external_optical" or
                 (mode=="external_arc" and at-st["opt_at"]<7500000 and
                  (not stamp or not output_evidence(out,mode) or not output_evidence(again,mode))))):
            row=read_return(st,data,(at,menu,port))
            if row[1]!="DTS":return row
            mode="external_arc"
        require(menu==st["menu"] and port=="3","detour changed")
        want=OPT_DIGEST if mode=="external_optical" else FED_ORIG
        # Inspect the output after the settings reply. That reply itself can
        # span the switch. Take no credit for an earlier pre-reply sample.
        out=output_ports()
        stamp=pcm_event(audio_events(),st["last_arc"],mode)
        again=output_ports()
        h=values("hdmi")
        if (mode=="external_arc" and stamp and at-stamp>1000000 and
                (again[3][0]=="On" or (again[2][3]=="Pass-Through" and again[3][0]=="Off"))):
            return joined_arc(st,data,stamp)
        if not (output_evidence(out,mode) and output_evidence(again,mode) and stamp):
            data.setdefault("conflict",[]).append([at,mode,row,out,stamp,again])
        require(output_evidence(out,mode) and output_evidence(again,mode) and stamp and
                st["last_arc"]<=stamp<=again[0] and 0<=again[0]-at<600000,"missing PCM output proof")
        require(row[9]==("1" if mode=="external_optical" else "0") and
                row[3] in ("HDMI_PORT1","HDMI_PORT3") and row[10:12]==["1","0"] and
                (row[3]=="HDMI_PORT1" or row[4]=="0") and edid_digest(3)==want
                and statnum("hd_status_accepts")==st["opt_count"],"unexpected output or EDID")
        require(h["HDMIConnected"]=="1" and h["Codec"] in ("NO_AUDIO","DTS") and
                h["SamplingRate"] in ("0","48000"),"unverified HDMI input")
        require(CLOCK()-st["opt_at"]<(8500000 if mode=="external_optical" else 16000000),
                "optical decision expired")
        st["proof"]=row[0]
        data.setdefault("input_only",[]).append([row[0],mode,row[2],h["N"],h["CTS"],stamp,again,st["opt_count"]])
    return row
