// Audit the extracted release, including binary payloads and CLI-generated metadata.
'use strict';
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const [root,control,ipk]=process.argv.slice(2);
const id='org.c5dts.passthrough', svc=id+'.service';
const app='usr/palm/applications/'+id, service='usr/palm/services/'+svc;
const json=name=>JSON.parse(fs.readFileSync(path.join(root,name),'utf8'));
const meta=json(app+'/appinfo.json'), pkg=json('usr/palm/packages/'+id+'/packageinfo.json');
const serviceInfo=json(service+'/services.json');
assert.equal(meta.id,id);
assert.equal(meta.vendor,'DTS Passthrough Project');
assert.equal(pkg.id,id);
assert.equal(pkg.app,id);
assert.equal(pkg.version,meta.version);
assert.deepEqual(pkg.services,[svc]);
assert.equal(serviceInfo.id,svc);
assert.deepEqual(serviceInfo.services.map(e=>e.name),[svc]);
assert.equal(path.basename(ipk),'LG-C5-DTS-Passthrough_'+meta.version+'_arm.ipk');
const headers=fs.readFileSync(control,'utf8').split(/\r?\n/);
for (const header of ['Package: '+id,'Version: '+meta.version,'Architecture: arm']) assert(headers.includes(header));
let credits=0, files=0;
function audit(name,bytes) {
  assert(!/mihir/i.test(name),'unexpected name in path');
  if(name===app+'/app.js'){
    const source=bytes.toString('utf8');
    // The minifier can keep a version constant instead of inlining it.
    const literal='DTS Passthrough  ·  '+meta.version+'  ·  @mihir-io';
    const indirect=source.match(/DTS Passthrough  ·  ["']\+([a-zA-Z_$][\w$]*)\+["']  ·  @mihir-io/);
    if(indirect) assert(['"',"'"].some(q=>source.includes(indirect[1]+'='+q+meta.version+q)));
    const credit=indirect?indirect[0]:literal;
    const start=source.indexOf(credit);
    assert(start>=0 && /case["']credits["']:.*Software credits/.test(source.slice(Math.max(0,start-95),start)));
    bytes=Buffer.from(source.replace(credit,''));
    credits++;
  }
  for(const encoding of ['latin1','utf16le'])
    assert(!/mihir/i.test(bytes.toString(encoding))&&!/mihir/i.test(bytes.subarray(1).toString(encoding)),name);
}
audit('control',fs.readFileSync(control));
function visit(base=''){
  for(const entry of fs.readdirSync(path.join(root,base),{withFileTypes:true})){
    const file=path.posix.join(base,entry.name);
    if(entry.isDirectory()) visit(file);
    else { assert(entry.isFile()); audit(file,fs.readFileSync(path.join(root,file))); files++; }
  }
}
visit();
assert.equal(credits,1);
console.log('Checked package IDs and credit isolation across control data and '+files+' files.');
