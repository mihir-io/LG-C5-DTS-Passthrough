'use strict';
const TV = (() => {
  const service='org.c5dts.passthrough.service';
  const inFlight=new Set();
  // Retain the native bridge until the reply, even if the page loses focus.
  function call(uri, body, wait=18000) {
    return new Promise((resolve,reject)=>{
      const Bridge=window.PalmServiceBridge || window.WebOSServiceBridge;
      if (!Bridge) { reject(Error('No webOS service bus')); return; }
      const b=new Bridge();
      inFlight.add(b);
      const finish=(reason,value)=>{
        if (!inFlight.delete(b)) return;
        clearTimeout(timeout);
        if (reason) reject(Error(reason));
        else resolve(value);
      };
      const timeout=setTimeout(()=>finish('No reply'),wait);
      b.onservicecallback=(response)=>{
        try {
          const result=JSON.parse(response);
          if (result.returnValue !== true) finish(result.errorText||'Service rejected the request');
          else finish(null,result);
        } catch (_) { finish('Invalid reply'); }
      };
      try { b.call('luna://'+uri,JSON.stringify(body)); }
      catch (_) { finish('Service unavailable'); }
    });
  }
  async function request(method,body={}) {
    const data=(await call(service+'/'+method,body,40000)).data;
    if (!data || data.ok===false) throw Error(data && data.reason || 'Operation declined');
    return data;
  }
  async function probe() {
    const r=await call(service+'/probe',{},8000);
    if (r.api!==1 || typeof r.root!=='boolean') throw Error('Service version mismatch');
    return r.root;
  }
  async function grant() {
    // Explicit foreground consent only. The service name cannot be changed.
    let error;
    try { await call('org.webosbrew.hbchannel.service/elevateService',{id:service},120000); }
    catch (e) { error=e; }
    try { await call(service+'/quit',{},3000); } catch (_) { /* already closed */ }
    for(let n=0; n<4; n++) {
      await new Promise(r=>setTimeout(r,900+n*250));
      try { if (await probe()) return; } catch (_) { /* LS2 is registering */ }
    }
    throw error || Error('Homebrew permission required');
  }
  async function identity() {
    try {
      const data=await call('com.webos.service.tv.systemproperty/getSystemInfo',
        {keys:['modelName','firmwareVersion','sdkVersion']},5000);
      const name=(data.modelName||'').split('.')[0];
      return {name:/^[a-zA-Z0-9-]{4,18}$/.test(name)?name:'',
        version:/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(data.firmwareVersion)?data.firmwareVersion:''};
    } catch (_) {return {};}
  }
  return {probe,request,grant,identity};
})();
