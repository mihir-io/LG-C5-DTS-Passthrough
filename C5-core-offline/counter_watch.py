"""Split timing experiment. The TV observer has its own 9 ms schedule.
Observed messages mean that the TV clock is healthy at response time.
They cannot certify a 20 ms total age of an underlying sample at the Onn.
No playback or changes to audio configuration.
"""
if "Window" not in globals():
    from direct_observer import (Window,stamp,encode,decode,observe,wait_msg,PACK,TICKET,
                                 SAMPLE,PRE,HELLO,WARM,ECHO,STOP,DONE,ASK,OBSERVED,
                                 LIMIT,SESSION,select,socket)

def watch_dialogue(remote,channel,key,epoch,n):
    local=Window(1000,rolling=True)
    history=[]
    replies=[]
    sent=0
    started=stamp()
    origin=0
    def emit(kind,sn):
        data=encode(key,epoch,kind,sn)
        if remote.send(data)!=len(data): raise IOError("send")
    def end(reason):
        local.cut(reason)
        return dict(state=local.reason,observations=sent,rows=replies,local=history,
                    elapsed_us=stamp()-started,active_us=stamp()-origin if origin else 0)
    try:
        emit(HELLO,n)
        for i in range(1,PRE+1):
            msg=wait_msg(remote,stamp()+400000)
            if not msg or decode(key,epoch,msg)!=(WARM,i): return end("warmup")
            r=observe(channel,-i,stamp()+100000)
            if not r or r[0]!=-i or not r[3]: return end("baseline")
            emit(ECHO,i)
        # The last warmup sample expires normally, including during the
        # interval before the first direct request.
        last_good=r[1]
        peer_due=last_good+LIMIT
        origin=stamp()
        next_read=origin
        while True:
            now=stamp()
            stop=min(last_good+LIMIT,peer_due,origin+SESSION+20000)
            if now>=stop: return end("peer_expired" if stop==peer_due else "observer_expired")
            if not local.opened and now>=next_read:
                sn=local.sent+1
                if not local.enter(sn,now):return end("clock")
                channel.sendall(TICKET.pack(sn))
                next_read=max(origin+sn*9000,now+7500)
                if next_read>=origin+SESSION: next_read=origin+SESSION+LIMIT
            wake=min(stop,next_read) if not local.opened else min(stop,local.due)
            ready=select.select([channel,remote],[],[],max(0,wake-stamp())/1e6)[0]
            if channel in ready:
                value=SAMPLE.unpack(channel.recv(SAMPLE.size))
                done=stamp()
                history.append([local.prior-origin,value[2]-value[1],done-origin])
                if done>=stop or not local.finish(value,done):return end("observer_expired")
                last_good=local.prior
            if remote not in ready: continue
            kind,sn=decode(key,epoch,remote.recv(53))
            at=stamp()
            if at>=peer_due:return end("peer_expired")
            if at>=last_good+LIMIT:return end("observer_expired")
            if kind==STOP:return end("source_stopped")
            if kind==DONE:
                return end("complete" if sent==sn and n<=sn<=2*n else "bad_completion")
            if kind!=ASK or sn!=sent+1 or sent>=2*n:return end("bad_request")
            data=encode(key,epoch,OBSERVED,sn)
            t=stamp()
            if t>=min(peer_due,last_good+LIMIT):return end("send_expired")
            if remote.send(data)!=len(data):return end("send_failed")
            replies.append([at-origin,t-last_good,t-origin])
            sent+=1
            peer_due=at+LIMIT
    except (OSError,ValueError) as exc:
        return end("transport_"+type(exc).__name__)
