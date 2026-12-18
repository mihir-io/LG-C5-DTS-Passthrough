"""PCM trial. This C5 program observes only, sends one active reply and
withholds the second. No service call, mixer adjustment or file output.
The host concatenates the project's existing read-only helpers in memory.
"""
def observe_pcm_loss(port,key,epoch):
    require(1024<=port<=65535 and len(key)==32 and epoch>0,"control address")
    base=preview()["samples"][-1]
    sensor=CounterPCM(base)
    reads=[]
    questions=[]
    errors=[]
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind(("192.0.2.230",0))
        sock.connect(("192.0.2.227",port))
        sock.setblocking(False)
        def send(t,i):
            data=encode(key,epoch,t,i)
            require(sock.send(data)==len(data),"control")
        send(HELLO,8)
        for i in range(1,5):
            msg=wait_msg(sock,CLOCK()+400000)
            require(msg and decode(key,epoch,msg)==(WARM,i),"warmup")
            send(ECHO,i)
        start=CLOCK()
        finish=start+1650000
        next_read=start
        while CLOCK()<finish:
            if CLOCK()>=next_read:
                began=CLOCK()
                try:
                    sensor.read()
                    reads.append([began-start,CLOCK()-began])
                except Exception as e:
                    errors.append([began-start,str(e)])
                    break
                next_read=began+18000
            if not select.select([sock],[],[],max(0,min(next_read,finish)-CLOCK())/1e6)[0]:
                continue
            data=sock.recv(53)
            tag,i=decode(key,epoch,data)
            now=CLOCK()
            if tag!=ASK or i!=len(questions)+1 or i>2:
                errors.append([now-start,"unexpected sequence"])
                break
            questions.append(now-start)
            if i==1:
                send(OBSERVED,i)
                finish=now+230000
            # The second request gets no reply. Keep the socket open and
            # continue observing so the source must use its own timer.
        elapsed=CLOCK()-start
    print(json.dumps(dict(before=base,questions_us=questions,errors=errors,
        elapsed_us=elapsed,read_us=reads,after=final_pcm(base)),separators=(",",":")),flush=True)
