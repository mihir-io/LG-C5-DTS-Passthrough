"""Stock C5 audio preflight, sent via isolated stdin. No kernel extension,
control writes, unmute, or output files. Only stock module metadata is read.
"""
import struct

def module_record(path):
    with open(path,"rb") as src:
        data=src.read(16777216)
    require(len(data)<16777216 and data[:6]==b"\x7fELF\x02\x01" and
            struct.unpack_from("<HH",data,16)==(1,183),"module type")
    off,=struct.unpack_from("<Q",data,40)
    size,count,idx=struct.unpack_from("<HHH",data,58)
    require(size==64 and 0<idx<count<4096 and off+size*count<=len(data),"sections")
    sections=[struct.unpack_from("<IIQQQQIIQQ",data,off+size*i) for i in range(count)]
    def part(s):
        require(s[4]+s[5]<=len(data),"truncated section")
        return data[s[4]:s[4]+s[5]]
    strings=part(sections[idx])
    names={strings[s[0]:].partition(b"\0")[0]:s for s in sections}
    version,=[s[9:].decode("ascii") for s in part(names[b".modinfo"]).split(b"\0") if s.startswith(b"vermagic=")]
    rel=names.get(b".rela.gnu.linkonce.this_module")
    offsets=[]
    if rel:
        sym=sections[rel[6]]
        symtab,labels=part(sym),part(sections[sym[6]])
        require(rel[9]==sym[9]==24,"relocations")
        for addr,info,addend in struct.iter_unpack("<QQq",part(rel)):
            label,=struct.unpack_from("<I",symtab,(info>>32)*24)
            tag=labels[label:].partition(b"\0")[0]
            if tag in (b"init_module",b"cleanup_module"):
                require(addend==0,"layout")
                offsets.append([tag.decode("ascii"),addr])
    return dict(name=os.path.basename(path),vermagic=version.rstrip(),
                size=names[b".gnu.linkonce.this_module"][5],
                entries=dict(offsets),sha256=hashlib.sha256(data).hexdigest())

def audio_absent():
    return not any(os.path.exists("/sys/module/"+s) for s in
                   ("earc_route","dts_gate","dts_core_route","gh_dts_native")) and (
        not os.path.exists("/dev/earc_route") and not os.path.exists("/var/lib/lg-dts-core/enabled"))

def stock():
    system_check()
    require(audio_absent(),"other audio tool active")
    base=preview()["samples"][-1]
    roots=set(os.path.realpath(d+os.uname().release) for d in ("/lib/modules/","/usr/lib/modules/"))
    files=sorted({os.path.join(path,f) for d in roots for path,_,ns in os.walk(d)
                  for f in ns if f.endswith(".ko") and not f.startswith("earc_route")})
    modules=[]
    for path in files:
        m=module_record(path)
        if "init_module" in m["entries"]:modules.append(m)
        if len(modules)==8:break
    # Check the presence of LG sound functions without returning any addresses.
    labels="audio_hal_earc_set_mute audio_hal_earc_set_output_format _cb_output_status " \
           "_set_output alsa_decoder_codec alsa_decoder_start input_set_hdmi input_drop_data " \
           "input_get_hdmi_codec aimc_set_property sndout_earc_output_type sndout_mute_input " \
           "aud_hal_dts_supported bm_get_block_info_by_index"
    counts=dict.fromkeys(labels.split(),0)
    with open("/proc/kallsyms","r") as src:
        for ln in src:
            v=ln.split()
            if len(v)==3 and v[2] in counts and v[1].lower()=="t" and v[0].strip("0"):
                counts[v[2]]+=1
    sig="/sys/module/module/parameters/sig_enforce"
    sign=lines(sig)[0] if os.path.isfile(sig) else "unreported"
    end=snapshot()
    require(identity(base)==identity(end) and observed(base)==observed(end)
            and base["underflow"]==end["underflow"] and audio_absent(),"PCM route changed")
    return dict(build=BUILD,release=os.uname().release,before=base,after=end,driver_labels=counts,
                stock=modules,signature_enforced=sign,audio_extensions_absent=True)
