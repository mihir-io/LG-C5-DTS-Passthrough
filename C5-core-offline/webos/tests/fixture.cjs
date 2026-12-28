// Test-only in-memory adapter, excluded from the webOS package.
function mock(init) {
  const app='org.c5dts.passthrough.service/';
  const hbc='org.webosbrew.hbchannel.service/elevateService';
  const digest='bfe8c36477659caa117d67ccf1299d8363ef74f0c58820399d47e5d937b9bdcc';
  const fingerprint={sha256:digest,bytes:3051096,matches:true,elfBits:32,machine:40};
  const mk=name=>({name,present:true,fingerprint});
  const support={schema:'c5-support-v1',platform:{model:'OLED77C5PUA',firmware:'33.31.69',webOS:'10.3.1',
    target:true,kernelVersion:'5.4.268',releaseMatches:true,releaseSha256:digest,
    supervisorVersion:'0.1.0',manualOnly:false,pollIntervalMs:2000},identityAvailable:true,kernelBuildMatches:true,
    kernelNotesSha256:digest,kernelConfigSha256:digest,moduleScanComplete:true,
    stockModules:['8733bu.ko','88x2cu.ko','88x2eu.ko','DVBCIUSB.ko','a8303.ko','a8303jp.ko','aspectratiodrv.ko','atsc_dtv_soc.ko'].map(mk),
    audioLibraries:['libarccontrollerLib.so.1.0.0','libextinput-service.so.1.0.0','libumi.so.1.0.0',
      'libhdmi-conn-protocol.so.1.0.0','libdile_audio_direct.so.1','libaudcommon.so.1'].map(mk),
    interfaces:{audioModule:true,hdmi:true,output:true,resetCounter:true,audioTimeoutMatches:true,
      configurationService:true,temporaryStorage:true,driverPresent:false},supervisorSha256:digest};
  const store=window.fixture={root:true,mode:null,state:'not_installed',sameRelease:true,filesMatch:true,
    syslogEnabled:false,syslogEndpoint:null,trace:{active:false,events:[]},requested:[],support, ...init};
  store.settings={soundOutput:'external_arc',soundOutputDigital:'passThrough',eArcSupport:'on',
    inputAudioFormatHDMI1:'bitstream',inputAudioFormatHDMI2:'bitstream',inputAudioFormatHDMI3:'bitstream',
    inputAudioFormatHDMI4:'bitstream',...init.settings};
  store.writes=[];
  const soundOps={
    outputHdmi:['soundOutput','external_arc'],
    outputOptical:['soundOutput','external_optical'],
    outputSpeakers:['soundOutput','tv_speaker'],
    digitalPass:['soundOutputDigital','passThrough'],
    digitalAuto:['soundOutputDigital','auto'],
    digitalPcm:['soundOutputDigital','pcm'],
    earcOn:['eArcSupport','on'],
    earcOff:['eArcSupport','off'],
    hdmi1Bitstream:['inputAudioFormatHDMI1','bitstream'],
    hdmi1Pcm:['inputAudioFormatHDMI1','pcm'],
    hdmi2Bitstream:['inputAudioFormatHDMI2','bitstream'],
    hdmi2Pcm:['inputAudioFormatHDMI2','pcm'],
    hdmi3Bitstream:['inputAudioFormatHDMI3','bitstream'],
    hdmi3Pcm:['inputAudioFormatHDMI3','pcm'],
    hdmi4Bitstream:['inputAudioFormatHDMI4','bitstream'],
    hdmi4Pcm:['inputAudioFormatHDMI4','pcm']
  };
  function dispatch(uri,body) {
    if(uri==='com.webos.service.tv.systemproperty/getSystemInfo')
      return {modelName:'OLED77C5PUA',firmwareVersion:store.blocked?'99.01.00':'33.31.69',sdkVersion:'10.3.1'};
    if(uri===hbc && body.id==='org.c5dts.passthrough.service') { store.root=true;return {}; }
    if(!uri.startsWith(app)) throw Error('unexpected service call');
    const method=uri.slice(app.length);
    const dest=['syslogSave','syslogSwitch','syslogStart','syslogTest'].includes(method);
    if(dest? (Object.keys(body).join(',')!=='endpoint'||typeof body.endpoint!=='string'):JSON.stringify(body)!=='{}') throw Error('unexpected payload');
    if(method==='status' && store.statusFailures>0 && store.requested.includes(store.afterMethod)) {
      store.statusFailures--;
      return {data:{ok:false,reason:'installer busy or different filesystem'}};
    }
    if(store.fail===method) return {data:{ok:false,reason:store.reason||'model restoration not confirmed'}};
    if(method==='prepareBadges') {
      if(store.state==='armed'&&!store.canResume) store.state='loaded';
      return {data:{complete:!store.cached,prepared:store.cached?[1,2,4]:[1,2,3,4]}};
    }
    if(/^badgeHdmi[134]$/.test(method)) return {data:{requested:true,readerObserved:!store.cached}};
    if(method==='soundRead') return {data:{settings:{...store.settings},returnPort:2,
      link:!store.unconfirmed&&store.settings.soundOutput==='external_arc'?(store.settings.eArcSupport==='on'?'eARC':'ARC'):null}};
    if(Object.hasOwn(soundOps,method)) {
      if(store.earcRace && method==='earcOn') {
        store.settings.soundOutput='tv_speaker';
        return {data:{ok:false,reason:'sound settings changed'}};
      }
      const [k,v]=soundOps[method];
      store.writes.push([k,v]);
      if(!store.ignoreChange) store.settings[k]=v;
      if(store.returnFallback&&method==='hdmi2Pcm') store.settings.soundOutput='tv_speaker';
      return {data:{changed:true,verified:true}};
    }
    switch(method) {
      case 'syslogSave':case 'syslogSwitch':case 'syslogStart':case 'syslogStop':case 'syslogTest':case 'syslogStatus':
        if(!store.root||store.state==='not_installed')throw Error('missing installation');
        if(method==='syslogSave'||method==='syslogSwitch'){
          if(store.syslogEnabled!==(method==='syslogSwitch'))throw Error('stale write');
          store.syslogEndpoint=body.endpoint;
        }
        if(method==='syslogTest'||method==='syslogStart'){
          if(!store.syslogEndpoint||store.syslogEndpoint!==body.endpoint)throw Error('destination changed');
          if(method==='syslogTest'&&!store.syslogEnabled)throw Error('paused');
          store.syslogEnabled=true;
        }
        if(method==='syslogStop') store.syslogEnabled=false;
        return {data:{syslogEnabled:store.syslogEnabled,syslogEndpoint:store.syslogEndpoint}};
      case 'probe':return {api:1,root:store.root};
      case 'quit':return {};
      case 'bootOn':if(store.bootBlock) throw Error('boot blocked');store.startOnBoot=true;return {data:{startOnBoot:true}};
      case 'bootOff':store.startOnBoot=false;return {data:{startOnBoot:false}};
      case 'status':return {data:{startOnBoot:!!store.startOnBoot,bootBlock:store.bootBlock||null,syslogEnabled:store.syslogEnabled,state:store.state,installed:store.state!=='not_installed',
        mode:store.mode,canResume:store.canResume,driverPresent:store.state==='loaded',filesMatch:store.filesMatch,sameRelease:store.sameRelease,
        hdmiInput:store.state==='loaded'?'dts_hd':null}};
      case 'check':return {data:{eligible:!store.blocked,reason:store.blocked?'unsupported television or firmware':null}};
      case 'verboseShow':return {data:store.trace};
      case 'verboseOn':store.trace={active:true,status:'recording',events:[{elapsed_ms:0,event:'recording_started'},{elapsed_ms:4000,event:'loaded'}]};return {data:store.trace};
      case 'verboseOff':store.trace={...store.trace,active:false,status:'stopped'};return {data:store.trace};
      case 'verboseClear':store.trace={active:false,status:'empty',events:[]};return {data:store.trace};
      case 'support': {
        const {status,events}=store.trace;
        return {data:{...store.support,...(events.length?{verbose:{status,events}}:{})}};
      }
      case 'receipt':return {data:{filesMatch:store.filesMatch,activation:store.mode?{mode:store.mode}:null,
        installation:{receipt:'c5-launcher/installation.json',directories:['c5-launcher','c5-launcher/bin'],runtime:{temporaryDiagnostics:'/tmp/c5-dts-debug/trace',module:'earc_route'},
          files:['c5-launcher/bin/c5-supervisor','c5-launcher/bin/earc_route-5.4.ko'].map(path=>({path,mode:'0700',sha256:digest})),
          activation:{setting:'tv.model.edidType',before:'TrueHD',enabled:'TrueHD+dts',stateFiles:['pending','armed','spent','stop','disabled','earc-restore']}}}};
      case 'install':store.state='disabled';return {data:{installed:true,activationRequested:false}};
      case 'enable':
        store.mode='manual';store.canResume=false;
        store.state=store.armFirst?'armed':'loaded';
        return {data:{monitor:'requested',mode:store.mode}};
      case 'disable':case 'uninstall':
        store.startOnBoot=false;
        if(store.wait>0) {store.wait--;store.state='disabling';return {data:{complete:false,retryRelease:true,waitReason:store.waitReason}};}
        store.mode=null;
        store.state=method==='disable'?'disabled':'not_installed';
        return {data:{complete:true,hdmiProfilesVerified:!store.unverified}};
      default:throw Error('unknown operation');
    }
  }
  window.PalmServiceBridge=class {
    call(url,json) {
      const uri=url.slice(7);
      store.requested.push(uri.slice(uri.lastIndexOf('/')+1));
      const result=dispatch(uri,JSON.parse(json));
      setTimeout(()=>this.onservicecallback(JSON.stringify({returnValue:true,...result})),store.delay||2);
    }
  };
}
module.exports=mock;
