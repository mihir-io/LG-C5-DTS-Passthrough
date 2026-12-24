'use strict';
// A phone can read the whole report as plain JSON. Keep every derived field
// while shortening the repeated per-file keys and hex strings for the QR code.
const Report = (() => {
  function compact(r) {
    if(r.schema!=='c5-support-v1') throw Error('Incompatible support report');
    function digest(hex) {
      if(!hex) return null;
      if(!/^[a-f0-9]{64}$/.test(hex)) throw Error('Invalid fingerprint');
      return btoa(String.fromCharCode(...hex.match(/../g).map(h=>parseInt(h,16))));
    }
    const files=[...r.stockModules,...r.audioLibraries].map(({name,present,fingerprint:f})=>
      [name,+present,...(f?[digest(f.sha256),f.bytes,+f.matches,f.elfBits,f.machine]:[])]);
    const out={schema:'c5-qr-v1',platform:r.platform,identityAvailable:r.identityAvailable,
      kernelBuildMatches:r.kernelBuildMatches,kernelNotesSha256:r.kernelNotesSha256,
      kernelConfigSha256:r.kernelConfigSha256,moduleScanComplete:r.moduleScanComplete,
      supervisorSha256:r.supervisorSha256,interfaces:r.interfaces,
      columns:['name','present','sha256_base64','bytes','matches','elfBits','machine'],files};
    if(r.verboseUnavailable) out.verboseUnavailable=true;
    if(r.verbose) {
      const {status,events}=r.verbose;
      const allowed=new Set(['recording_started','enabled','listening','claimed','audit_complete','loaded',
        'profile_requested','profile_verified','profile_unconfirmed','profile_suppressed',
        'standby_power','standby_audio','standby_read','standby_sampling','standby_clock','standby_changed',
        'standby_gap','standby_ready','standby_released','standby_ack','boot_unconfirmed','owner_failed',
        'health_failed','release_failed','ack_failed','rearm_failed','power_hint','power_fallback',
        'verified','standby','awake','retired','model_restored','disable_requested','stopped','refused']);
      if(!['recording','stopped','expired','full'].includes(status)||!Array.isArray(events))
        throw Error('Invalid history');
      // Each row refers to the zero-based name table in this same report.
      // Preserve order, repeated events and the original millisecond times.
      const names=[],rows=events.map(({elapsed_ms:ms,event})=>{
        if(!Number.isSafeInteger(ms)||ms<0||ms>=900000||!allowed.has(event)) throw Error('Invalid event');
        if(!names.includes(event)) names.push(event);
        return [ms,names.indexOf(event)];
      });
      if(rows.length) out.verbose={status,names,columns:['elapsed_ms','name_index'],events:rows};
    }
    return out;
  }
  function parts(r) {
    const text=JSON.stringify(compact(r));
    if(text.length<=2170) return [text];
    const rows=text.match(/.{1,1500}/g);
    return rows.map((s,i)=>'C5 '+(i+1)+'/'+rows.length+'\n'+s);
  }
  function paint(canvas,value) {
    const code=qrcode(0,'M');
    code.addData(value,'Byte');
    code.make();
    const count=code.getModuleCount(), unit=Math.floor(840/(count+8));
    const w=(count+8)*unit;
    canvas.width=canvas.height=w;
    const ctx=canvas.getContext('2d');
    ctx.fillStyle='#fff'; ctx.fillRect(0,0,w,w);
    ctx.fillStyle='#000';
    for(let i=0;i<count;i++) for(let j=0;j<count;j++) {
      if(code.isDark(i,j)) ctx.fillRect((j+4)*unit,(i+4)*unit,unit,unit);
    }
  }
  return {parts,paint};
})();
