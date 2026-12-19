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
    return {schema:'c5-qr-v1',platform:r.platform,identityAvailable:r.identityAvailable,
      kernelBuildMatches:r.kernelBuildMatches,kernelNotesSha256:r.kernelNotesSha256,
      kernelConfigSha256:r.kernelConfigSha256,moduleScanComplete:r.moduleScanComplete,
      supervisorSha256:r.supervisorSha256,interfaces:r.interfaces,
      columns:['name','present','sha256_base64','bytes','matches','elfBits','machine'],files};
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
