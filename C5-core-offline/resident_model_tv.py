"""One reversible webOS setting. Restore via the same service and check exact bytes."""
def model_snapshot():
    return dict(profile=profile(),db=db_digest(),services=identity_services(),cache=cache_check(),
                ports=[edid_digest(i) for i in range(1,5)],templates=arc_template(),connected=receiver())

def model_set(key):
    require(key in (ORIGINAL,TRIAL),"profile request")
    request_audio("setConfigs","config",{"configs":{KEY:key}})
    require(profile()==key,"profile confirmation")

def model_restore():
    for i in range(3):
        try:
            require(profile() in (TRIAL,ORIGINAL),"unexpected model")
            if profile()==TRIAL or db_digest()==CHANGED_DB:model_set(ORIGINAL)
            if profile()==ORIGINAL and db_digest()==REF["profile"]["db"]:return
        except Exception:
            if i==2:raise
        time.sleep(.65)
    raise ValueError("unconfirmed restoration")

def model_prepare():
    require(profile()==ORIGINAL and db_digest()==REF["profile"]["db"] and audio_absent(),"model baseline")
    expected=trial_db(REF["profile"]["db"])
    require(hashlib.sha256(expected["configd_factory_db.json"]).hexdigest()==CHANGED_DB["configd_factory_db.json"]
        and CHANGED_DB["configd_db.json"]==REF["profile"]["db"]["configd_db.json"],"unexpected profile database")

def model_alarm(seconds,close_fds=()):
    rd,wr=os.pipe()
    owner=os.fork()
    if not owner:
        os.close(wr)
        for fd in close_fds:os.close(fd)
        try:
            done=select.select([rd],[],[],seconds)[0] and os.read(rd,1)==b"D"
            if not done:
                model_restore()
                os._exit(2)
            os._exit(0)
        except BaseException:os._exit(3)
    os.close(rd)
    return owner,wr

def model_end(timer,record):
    pid,wr=timer
    try:
        model_restore()
        os.write(wr,b"D")
    except BaseException as exc:record["model_error"]=str(exc)[:110]
    finally:
        os.close(wr)
        record["alarm"]=os.waitpid(pid,0)[1]
    require(profile()==ORIGINAL and db_digest()==REF["profile"]["db"],"model restore verification")
    record["model_restored"]=True

def model_on(record):
    model_set(TRIAL)
    time.sleep(.85)
    snap=model_snapshot()
    record["policy"]=snap
    require(snap["profile"]==TRIAL and snap["db"]==CHANGED_DB,"model-only change")
    require(all(snap[k]==REF[k] for k in ("services","cache")) and
            snap["connected"]==REF["profile"]["connected"],"service state")
