"""Sample the existing driver checks between the slower webOS queries."""
class OpticalSampler:
    def __init__(self,r):
        self.lock=threading.Lock()
        self.end=threading.Event()
        self.windows=r["optical_counters"]=[]
        self.problem=None
        self.baseline=None
        self.worker=threading.Thread(target=self.during_route,daemon=True)
    def during_route(self):
        while not self.end.wait(.026):
            with self.lock:
                if self.baseline is not None:
                    try:self.sample()
                    except Exception as e:
                        self.problem=type(e).__name__+" "+str(e)[:78]
                        return
    def sample(self):
        try:
            counts=check_active(False)
        except Exception:
            if self.baseline is not None:
                self.windows[-1]["rejected"]=[CLOCK(),list(check_active.last),
                      [statnum(k) for k in ("input_starts","calls_matched","mute_fixes","hd_status_accepts")]]
            raise
        if self.baseline is not None:
            w=self.windows[-1]
            now=CLOCK()
            v=[counts[k] for k in ("input_starts","calls_matched","mute_fixes","hd_status_accepts")]
            w["samples"]+=1
            w["max_us"]=max(w["max_us"],now-w["last"])
            w["last"]=now
            if v!=w["changes"][-1][1]:w["changes"].append([now,v])
            require(now-w["start"]<16000000 and all(0<=a-b<=cap for a,b,cap in
                    zip(v,self.baseline,(3,12,9,0))),"optical activity budget")
        return counts
    def read(self,row):
        with self.lock:
            if self.problem:raise ValueError(self.problem)
            normal=row[8:10]==["On","0"]
            if not normal and self.baseline is None:
                t=CLOCK()
                self.baseline=list(check_active.last)+[statnum("hd_status_accepts")]
                self.windows.append(dict(start=t,changes=[[t,self.baseline]],last=t,samples=0,max_us=0))
            c=self.sample()
            if normal:self.baseline=None
            return c
    def healthy(self):
        with self.lock:
            if self.problem:raise ValueError(self.problem)

def guarded_listen(r,driver,pipe):
    global sampler
    sampler=OpticalSampler(r)
    sampler.worker.start()
    try:repeat_listen(r,driver,pipe)
    finally:
        sampler.end.set()
        sampler.worker.join(.8)
        require(not sampler.worker.is_alive(),"sampler join")
        sampler.healthy()
