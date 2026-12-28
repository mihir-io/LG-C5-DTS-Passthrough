// Exercise the UI actually extracted from the IPK. No service or TV is contacted.
'use strict';
const {chromium}=require('playwright');
const path=require('node:path');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const mock=require('./fixture.cjs');
const jsQR=require('jsqr');
const ui=path.resolve(fs.readFileSync('build/test-app-path','utf8').trim(),'index.html');
const qt=k=>'[data-key="'+k+'"]';
(async()=>{
  let page,checks=0;
  const errors=[];
  const browser=await chromium.launch();
  const eq=(a,b,msg)=>{assert.deepEqual(a,b,msg);checks++;};
  async function checkLayout() {
    const problems=await page.evaluate(()=>{
      const bad=[];
      for(const el of document.querySelectorAll('.dialog, .hero, .row, h1, h2, button,.datum,.hero .actions,.hero p, img,canvas')){
        const r=el.getBoundingClientRect();
        if(r.right>innerWidth+.5||r.left<-.5||r.top<-.5||r.bottom>innerHeight+.5 ||
          (el.scrollWidth>el.clientWidth+2 && !el.classList.contains('actions')) || (el.tagName==='IMG'&&!el.naturalWidth))bad.push([el.className,el.textContent.slice(0,19),r.bottom]);
      }
      const text=document.querySelector('.hero p'),button=document.querySelector('.hero button');
      if(button && (button.offsetHeight<70 || (button.getBoundingClientRect().top-text.getBoundingClientRect().bottom)<-1))
        bad.push('crowded '+document.querySelector('h1').textContent);
      return bad;
    });
    eq(problems,[],'Content clipped');
  }
  async function start(setup={},width=1920,simulate=true) {
    if(page)await page.close();
    page=await browser.newPage({viewport:{width,height:width*9/16}});
    page.setDefaultTimeout(4200);
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{if(!r.url().startsWith('file:')) errors.push('network request');});
    page.on('console',m=>{if(m.type()==='error') errors.push(m.text());});
    if(simulate)await page.addInitScript(mock,setup);
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.goto('file://'+ui);
    await page.waitForSelector('.hero button');
    await page.evaluate(()=>document.fonts.ready);
    await checkLayout();
  }
  async function checkBrand() {
    const shot=await page.screenshot();
    const m=await page.evaluate(async png=>{
      const img=new Image();
      img.src='data:image/png;base64,'+png;
      await img.decode();
      const canvas=document.createElement('canvas');
      canvas.width=img.width;canvas.height=img.height;
      const ctx=canvas.getContext('2d');
      ctx.drawImage(img,0,0);
      const logo=document.querySelector('.brand img').getBoundingClientRect();
      const scale=innerWidth/1920;
      const bottom=(left,width)=>{
        const h=Math.ceil(90*scale), w=Math.floor(width);
        const pixels=ctx.getImageData(Math.round(left),Math.round(58*scale),w,h).data;
        for(let y=h-1;y>=0;y--)
          for(let x=0;x<w;x++)if(pixels[4*(w*y+x)]>135)return y;
        return -1;
      };
      // The P has a straight stem on the baseline. The g has a descender.
      return [innerWidth,bottom(logo.left,logo.width),bottom(logo.right+20*scale,32*scale)];
    },shot.toString('base64'));
    console.log('Header at '+m[0]+'px, mark and P last ink rows',m.slice(1));
    eq(m[1]>0&&m[2]>0&&Math.abs(m[1]-m[2])<=1,true,'Header baseline');
  }
  const keys=async(...ks)=>{for(const k of ks)await page.keyboard.press(k);};
  const current=()=>page.evaluate(()=>document.activeElement.dataset.key);
  const click=async id=>{await page.locator(qt(id)).click();};
  const calls=()=>page.evaluate(()=>window.fixture.requested);
  const title=async t=>{
    // The Syslog progress dialog has the same title as the finished one.
    await page.waitForFunction(t=>document.querySelector('#title')?.textContent===t &&
      (t!=='Syslog'||document.querySelector('[data-key="sys-forward"]')!==null),t);
    await checkLayout();
  };
  const heading=async t=>{await page.waitForFunction(t=>document.querySelector('h1')?.textContent===t,t);await checkLayout();};
  const back=()=>page.evaluate(()=>document.dispatchEvent(new KeyboardEvent('keydown',{keyCode:461,bubbles:true})));
  const idle=()=>page.waitForFunction(()=>!document.querySelector('#modal .dialog'));
  try {
    await start();
    eq(await current(),'install');
    const metadata=require(path.join(path.dirname(ui),'appinfo.json'));
    eq(metadata.id,'org.c5dts.passthrough');
    eq(metadata.vendor,'DTS Passthrough Project');
    eq(await page.locator('.about .muted').innerText(),'v'+metadata.version);
    const formats=async()=>{
      await checkBrand();
      eq(await page.locator('.hero p').innerText(),await page.evaluate(()=>fixture.state)==='loaded'
        ?'All four HDMI inputs are checked every two seconds. The driver stays active after you close this app.'
        :'Pass DTS core over eARC, ARC or Optical.\nDTS-HD Master Audio requires eARC.');
      eq(await page.locator(qt('formats')+' .value').innerText(),'eARC / ARC / Optical');
      await click('formats');await title('Audio outputs');
      const list=await page.locator('.dialog .datum').evaluateAll(rows=>rows.map(el=>[...el.children].map(item=>item.textContent)));
      eq(list.slice(0,3),[['HDMI eARC','DTS core and DTS-HD Master Audio'],['HDMI ARC','DTS core only'],['Optical','DTS core only']]);
      eq((await page.locator('.dialog').innerText()).includes('DTS-HD Master Audio requires eARC.'),true);
      await back();await idle();
    };
    await formats();
    await keys('ArrowUp','ArrowUp');eq(await current(),'install');
    await keys('Enter');
    await title('Install audio software?');
    eq(await current(),'option0');
    await back(); eq(await current(),'install');
    eq((await calls()).includes('install'),false);
    eq(await page.locator(qt('nav-startup')).count(),0);
    await click('monitoring');await title('HDMI checks');await back();
    await click('install');await click('option1');
    await title('Installation complete');
    eq((await calls()).includes('enable'),false);
    await keys('ArrowRight','Enter');await title('Enable DTS?');
    await keys('ArrowRight','Enter');await idle();await heading('DTS is on');
    const badgeCalls=async()=>(await calls()).filter(c=>c.startsWith('badgeHdmi')||c==='prepareBadges'||c==='soundRead');
    eq(await badgeCalls(),['prepareBadges']);
    eq((await calls()).includes('enable'),true);
    eq((await calls()).filter(c=>['enable','disable'].includes(c)),['enable']);
    await click('nav-manage'); await checkLayout();
    await click('receipt');await title('Installation receipt');
    eq((await page.locator('.dialog').innerText()).includes('TrueHD'),true);
    await click('option1');await checkLayout();await click('option2');await checkLayout();await back();
    await click('disable');await title('Restore HDMI setting?');await click('option1');await idle();
    eq(await page.evaluate(()=>fixture.state),'disabled');
    await click('uninstall');await title('Restore TV and uninstall?');await click('option1');
    await title('Audio software removed');await back();await click('nav-overview');await heading('Ready to install');
    console.log('Remote install, cancel, manual activation, receipt, restore and removal passed');
    for(const reason of ['SSH startup disabled','SSH not listening','network unavailable','Homebrew startup changed']){
      await start({state:'disabled',bootBlock:reason},1280);
      await click('nav-manage');await checkLayout();await click('boot');await title('Start on Boot unavailable');
      eq((await calls()).includes('bootOn'),false);await back();
    }
    for(const state of ['disabled','loaded']){
      await start({state},1280);await click('nav-manage');await checkLayout();
      await click('boot');await title('Start DTS on boot?');await checkLayout();await back();
      eq((await calls()).includes('bootOn'),false);
      await click('boot');await click('option1');await idle();
      eq(await page.evaluate(()=>[fixture.startOnBoot,fixture.state]),[true,state]);
      await click('boot');await title('Turn off Start on Boot?');await click('option1');await idle();
      eq(await page.evaluate(()=>[fixture.startOnBoot,fixture.state]),[false,state]);
      eq((await calls()).filter(c=>['enable','disable'].includes(c)),[]);
    }
    await start({state:'loaded',startOnBoot:true,bootBlock:'SSH not listening'},1280);
    await click('nav-manage');await click('boot');await click('option1');await idle();
    eq(await page.evaluate(()=>fixture.startOnBoot),false);
    console.log('Homebrew opt-in, cancellation, SSH refusal and withdrawal passed');
    for(const mode of ['enable']) {
      await start({state:'disabled',armFirst:true});
      await click('enable');await title('Enable DTS?');await click('option1');await idle();
      await heading('DTS is on');
      eq((await calls()).filter(c=>[mode,'prepareBadges'].includes(c)),[mode,'prepareBadges']);
      eq(await badgeCalls(),['prepareBadges']);
      eq(await page.evaluate(()=>fixture.state),'loaded');
      eq(await page.getByText('HDMI panels refreshed',{exact:true}).count(),1);
    }
    await start({state:'recovery_required',mode:'manual',canResume:true});
    await heading('DTS has stopped');
    eq((await calls()).includes('enable'),false);
    await click('enable');await click('option1');await idle();await heading('DTS is on');
    await start({state:'waiting',mode:'manual'});
    eq(await badgeCalls(),[]);
    for(const opt of [{cached:true},{fail:'prepareBadges'}]) {
      await start({state:'disabled',...opt},1280);
      await click('enable');await title('Enable DTS?');await click('option1');await idle();
      await heading('DTS is on');
      eq(await badgeCalls(),['prepareBadges']);
      eq((await calls()).filter(c=>['enable','disable'].includes(c)),['enable']);
      eq(await page.getByText('For missing badges, use Refresh HDMI badges in Manage.',{exact:true}).count(),1);
      await click('nav-manage');await click('hdmiBadges');await title('Refresh HDMI badges');
      eq(await page.locator('.dialog .actions button').allTextContents(),['Cancel','HDMI 1','HDMI 3','HDMI 4']);
      await back();await idle();
      eq(await badgeCalls(),['prepareBadges','soundRead']);
    }
    console.log('Manual enable, no automatic input selection, partial and unavailable panel refresh passed');
    const waitPhase=async(text,request=1)=>{
      await page.waitForFunction(([text,request])=>{
        const active=document.querySelector('.restore .phase');
        return active?.textContent===text && !document.querySelector('.restore button[aria-disabled]') &&
          fixture.requested.filter(m=>m==='disable'||m==='uninstall').length===request;
      },[text,request],{timeout:8000});
      await checkLayout();
      eq(await page.locator('.phase').evaluate(e=>getComputedStyle(e).color),'rgb(255, 120, 120)');
      eq(await current(),'option0');
    };
    await start({state:'loaded',mode:'manual',sameRelease:false,wait:1,waitReason:'checking'},1280);
    await heading('Restore the TV');eq((await calls()).includes('check'),false);
    await click('uninstall');await title('Restore TV and uninstall?');await click('option1');
    await title('Restoring your TV');await waitPhase('Checking the audio path');
    await title('Audio software removed');
    eq((await calls()).filter(c=>c==='uninstall').length,2);
    eq(await page.locator('.dialog').innerText().then(t=>t.includes('All four HDMI profiles were verified')),true);

    // Do not replace the modal, move the remote focus or re-announce a
    // repeated phase when a service call completes with the same reason.
    await start({state:'loaded',mode:'manual',wait:4,waitReason:'detaching'},1280);
    await click('disable');await title('Restore HDMI setting?');
    eq(await page.locator('.dialog').innerText().then(t=>t.includes('even during playback')),true);
    await click('option1');await title('Disabling DTS');await waitPhase('Closing the HDMI session');
    await page.evaluate(()=>{
      window.releaseView={dialog:document.querySelector('.restore'),caption:document.querySelector('.phase'),
        button:document.activeElement,top:document.activeElement.getBoundingClientRect().top};
      fixture.delay=100;
    });
    await waitPhase('Closing the HDMI session',2);
    eq(await page.evaluate(()=>releaseView.caption===document.querySelector('.phase')),true);
    for(const [reason,text,id] of [['checking','Checking the audio path',3],['restoring','Restoring HDMI settings',4]]) {
      await page.evaluate(reason=>fixture.waitReason=reason,reason);
      await waitPhase(text,id);
      eq(await page.evaluate(()=>releaseView.dialog===document.querySelector('.restore') &&
        releaseView.button===document.activeElement && releaseView.top===document.activeElement.getBoundingClientRect().top),true);
    }
    await idle();await heading('DTS is off');
    eq((await calls()).filter(c=>c==='disable').length,5);
    for(const [reason,text] of [['decoder','Waiting for playback to stop'],['power','Waiting for the TV to wake'],
      ['releasing','Unloading the driver'],['referenced','Driver still in use'],
      ['unconfirmed','Waiting for driver status'],['unknown','Waiting for driver release']]) {
      await start({state:'loaded',mode:'manual',wait:1,waitReason:reason});
      await click('disable');await title('Restore HDMI setting?');await click('option1');await waitPhase(text);
      if(reason!=='decoder') eq(/stop playback/i.test(await page.locator('.dialog').innerText()),false);
      if(reason==='decoder') await back();else await keys('Enter');
      await idle();await heading('Restoration pending');
      eq((await calls()).filter(c=>c==='disable').length,1);
    }
    console.log('Disable phase color, stable dialog and focus, Check later, Back and restore passed');
    for(const setup of [{fail:'uninstall',reason:'HDMI restoration pending'},{unverified:true}]) {
      await start({state:'disabled',...setup},1280);
      await click('nav-manage');await click('uninstall');await title('Restore TV and uninstall?');
      await click('option1');await title('Couldn’t finish');
      eq(await page.locator('.dialog').innerText().then(t=>t.includes('could not confirm all four HDMI profiles')),true);
      eq((await page.locator('.dialog').innerText()).includes('unused input'),true);
      eq((await calls()).filter(c=>c==='uninstall').length,1);
      await checkLayout();
    }
    await start({state:'restore_pending',mode:'manual',fail:'disable',reason:'eARC restoration pending'},1280);
    await heading('Restoration pending');
    eq((await page.locator('.hero').innerText()).includes('driver may already be off'),true);
    await click('disable');await title('Restore HDMI setting?');
    eq((await page.locator('.dialog').innerText()).includes('HDMI and eARC may reconnect'),true);
    await checkLayout();await click('option1');await title('Couldn’t finish');
    eq((await page.locator('.dialog').innerText()).includes('could not confirm eARC'),true);
    eq((await calls()).filter(x=>x==='disable').length,1);
    await checkLayout();
    console.log('eARC interruption notice and incomplete route recovery passed');
    await start({state:'spent',mode:'manual',fail:'uninstall'});
    await click('nav-manage');await click('uninstall');await title('Restore TV and uninstall?');
    await click('option1');await title('Couldn’t finish');
    eq((await calls()).filter(c=>['install','enable'].includes(c)).length,0);
    await start({root:false});await heading('Allow TV access');
    eq((await calls()).includes('elevateService'),false);
    await click('permission');await title('Allow TV access?');await click('option1');await idle();
    await heading('Ready to install');eq((await calls()).includes('install'),false);
    console.log('Prior installation, quiet retry, restore failure and access consent passed');
    for(const failures of [1,2]) {
      await start({root:false,state:'waiting',mode:'manual',afterMethod:'elevateService',statusFailures:failures});
      await click('permission');await title('Allow TV access?');await click('option1');
      if(failures===2) {
        await title('Couldn’t confirm status');await checkLayout();
        eq((await page.locator('.dialog').innerText()).includes('without repeating the action'),true);
        await click('option1');
      }
      await idle();await heading('Turning DTS on');
      eq(await page.locator('.hero .badge').innerText(),'Waiting for audio hardware');
      eq((await calls()).filter(c=>c==='elevateService').length,1);
      eq((await calls()).filter(c=>['enable','install','disable','uninstall','prepareBadges'].includes(c)),[]);
    }
    for(const mode of ['enable']) {
      await start({state:'disabled',armFirst:true,afterMethod:mode,statusFailures:1});
      await click('enable');await title('Enable DTS?');await click('option1');await idle();await heading('DTS is on');
      eq((await calls()).filter(c=>[mode,'prepareBadges','disable'].includes(c)),[mode,'prepareBadges']);
      eq(await page.evaluate(()=>fixture.statusFailures),0);
    }
    await start({state:'disabled',fail:'enable',reason:'installer busy or different filesystem'});
    await click('enable');await title('Enable DTS?');await click('option1');await title('Couldn’t finish');
    eq((await page.locator('.dialog').innerText()).includes('installer may be busy'),true);
    eq((await calls()).filter(c=>['enable','prepareBadges'].includes(c)),['enable']);
    console.log('Transient and persistent verification errors, single grant, single activation and explicit refusal passed');
    await start({blocked:true});await heading('Setup unavailable');
    eq(await page.locator(qt('install')).count(),0);
    await click('nav-diagnostics');await click('trace');await title('Start verbose logging?');
    await click('option1');await idle();eq(await page.getAttribute(qt('trace'),'aria-checked'),'true');
    async function verifyReport(state,expected) {
      await click('report');await title('Support report');
      const summary=await page.locator('.dialog .datum').last().innerText();
      eq(summary.includes(expected.length?expected.length+' event':'No events in memory'),true);
      await click('option1');await title('Report details');await checkLayout();
      if(expected.length)eq((await page.locator('.dialog').innerText()).includes(expected[0].event),true);
      await back();
      await click('option2');await page.waitForSelector('#qr');await checkLayout();
      const snippets=[];
      for(let i=0;i<10;i++){
        const pixels=await page.evaluate(()=>{
          const el=document.querySelector('#qr'),size=el.width;
          const b=el.getContext('2d').getImageData(0,0,size,size).data;
          let string='';
          for(let i=0;i<b.length;i+=4)string+=b[i]===255?'1':'0';
          return {size,string};
        });
        const b=new Uint8ClampedArray(pixels.size**2*4);
        for(let i=0;i<pixels.string.length;i++){b.fill(pixels.string[i]==='1'?255:0,i*4,i*4+3);b[i*4+3]=255;}
        const decoded=jsQR(b,pixels.size,pixels.size);
        assert(decoded,'undecodable QR');
        snippets.push(decoded.data.replace(/^C5 \d+\/\d+\n/,''));
        const next=page.getByRole('button',{name:'Next',exact:true});
        if(!await next.count()) break;
        await next.click();await checkLayout();
      }
      const qr=JSON.parse(snippets.join(''));
      eq(qr.files.length,14); eq(qr.schema,'c5-qr-v1');
      eq(Buffer.from(qr.files[1][2],'base64').toString('hex'),qr.supervisorSha256);
      eq(/serialNumber|macAddress|\/usr\/lib|https?:/.test(JSON.stringify(qr)),false);
      if(expected.length) {
        eq(qr.verbose.status,state);
        eq(qr.verbose.columns,['elapsed_ms','name_index']);
        eq(qr.verbose.events.map(([elapsed_ms,i])=>({elapsed_ms,event:qr.verbose.names[i]})),expected);
      } else eq('verbose' in qr,false);
      console.log('Decoded '+state+' report with '+expected.length+' events in '+snippets.length+' code(s)');
      await back();await back();await idle();
    }
    const recorded=await page.evaluate(()=>fixture.trace.events);
    await verifyReport('recording',recorded);
    await click('trace');await title('Stop verbose logging?');await click('option1');await idle();
    eq(await page.getAttribute(qt('trace'),'aria-checked'),'false');
    eq(await page.evaluate(()=>fixture.trace.events),recorded);
    await verifyReport('stopped',recorded);
    const transitions=['profile_requested','profile_verified','profile_unconfirmed','profile_suppressed',
      'standby_power','standby_audio','standby_read','standby_sampling','standby_clock','standby_changed',
      'standby_gap','standby_ready','standby_released','standby_ack','boot_unconfirmed','owner_failed',
      'health_failed','release_failed','ack_failed','rearm_failed','power_hint','power_fallback']
      .map((event,i)=>({event,elapsed_ms:100*i}));
    await page.evaluate(events=>fixture.trace={status:'stopped',active:false,events},transitions);
    await verifyReport('stopped',transitions);
    for(const status of ['expired','full']) {
      const events=status==='full'?Array.from({length:410},(_,i)=>({elapsed_ms:i*2011,event:i%2?'awake':'retired'})):recorded;
      await page.evaluate(trace=>fixture.trace=trace,{active:false,status,events});
      await verifyReport(status,events);
    }
    await page.evaluate(events=>fixture.trace={status:'stopped',active:false,events},recorded);
    await click('events');await title('Event history');
    await click('option1');await title('Clear event history?');await click('option1');await idle();
    eq(await page.getAttribute(qt('trace'),'aria-checked'),'false');
    eq(await page.evaluate(()=>fixture.trace.events),[]);
    await verifyReport('empty',[]);
    await click('nav-about');await checkLayout();
    for(const [k,t] of [['privacy','Privacy and storage'],['credits','Software credits'],['formats','Audio outputs']]){
      await click(k);await title(t);
      if(k==='credits'){
        const copy=await page.locator('.dialog').innerText();
        for(const handle of ['@mihir-io','@josippapez','@rorygallagher2024','@dakenf','@Mokto','@webosbrew','@rsms','@kazuhikoarase','@simple-icons'])
          eq(copy.includes(handle),true);
        eq(copy.includes(metadata.version),true);
        eq(copy.match(/@mihir-io/g),['@mihir-io']);
        eq(/mihir/i.test(copy.replace('@mihir-io','')),false);
      }
      await back();
    }
    await start({state:'loaded',mode:'manual'},1280);
    await formats();
    await click('nav-manage');await checkLayout();
    await click('hdmiBadges');await title('Refresh HDMI badges');
    eq(await page.locator('.dialog .actions button').allTextContents(),['Cancel','HDMI 1','HDMI 3','HDMI 4']);
    await click('option1');await title('Reopen HDMI 1?');await back();await idle();
    eq((await calls()).some(c=>c.startsWith('badgeHdmi')),false);
    await click('hdmiBadges');await title('Refresh HDMI badges');
    await click('option2');await title('Reopen HDMI 3?');await click('option1');await idle();
    eq((await calls()).filter(c=>c.startsWith('badgeHdmi')),['badgeHdmi3']);
    eq(await page.evaluate(()=>fixture.writes),[]);
    await start({state:'loaded',mode:'manual',cached:true},1280);
    await click('nav-manage');await click('hdmiBadges');await title('Refresh HDMI badges');
    await click('option1');await title('Reopen HDMI 1?');await click('option1');await title('Couldn’t finish');
    eq((await page.locator('.dialog').innerText()).includes('read the badge data'),true);
    eq(await page.evaluate(()=>fixture.writes),[]);
    await start({state:'waiting',mode:'manual',fail:'badgeHdmi4'});
    await click('nav-manage');await click('hdmiBadges');await title('Refresh HDMI badges');
    await click('option3');await title('Reopen HDMI 4?');await click('option1');await title('Couldn’t finish');
    await back();await idle();
    await start({state:'disabled'});
    await click('nav-manage');eq(await page.locator(qt('hdmiBadges')).count(),0);
    await click('nav-about');await click('credits');await title('Software credits');
    for(const setup of [{filesMatch:false,state:'disabled'},{state:'disabling',mode:'manual'},
      {state:'armed',mode:'manual'},{state:'waiting',mode:'manual'},{state:'recovery_required',mode:'manual'},
      {state:'starting_or_releasing',mode:'manual'},{state:'loaded',mode:'manual'},{state:'disabled'}])
      await start(setup,1280);
    await start({settings:{soundOutputDigital:'auto',soundOutput:'tv_speaker',eArcSupport:'off',inputAudioFormatHDMI4:'pcm'}});
    const checklist=async()=>{await page.waitForSelector('.checklist .setting');await title('TV sound checklist');};
    const writes=()=>page.evaluate(()=>fixture.writes);
    await click('nav-diagnostics');await checkLayout();
    await click('soundChecklist');await checklist();
    eq(await current(),'sound-0');
    eq(await page.locator('.setting.matched').count(),3);
    await keys('ArrowDown','Enter');await title('Digital Sound Output');
    eq(await current(),'option0');
    await back();eq(await current(),'sound-1');eq(await writes(),[]);
    await keys('Enter','ArrowRight','Enter');await checklist();
    eq(await current(),'sound-1');eq(await writes(),[['soundOutputDigital','passThrough']]);
    for(const [idx,name] of [[0,'Sound Out'],[2,'eARC Support'],[6,'HDMI 4 input format']]){
      await click('sound-'+idx);await title(name);await click('option1');await checklist();
    }
    eq(await writes(),[['soundOutputDigital','passThrough'],['soundOutput','external_arc'],['eArcSupport','on'],['inputAudioFormatHDMI4','bitstream']]);
    eq(await page.locator('.setting.matched').count(),7);
    eq(await page.locator('.receiver').innerText(),'eARC connected  ·  HDMI 2'.replaceAll('  ',' '));
    await click('sound-3');await title('HDMI 1 input format');
    await page.evaluate(()=>fixture.settings.inputAudioFormatHDMI3='pcm');
    await click('option1');await checklist();
    eq((await writes()).length,4);
    eq((await page.locator('.checklist p').innerText()).includes('Settings changed'),true);
    await page.evaluate(()=>{fixture.settings.inputAudioFormatHDMI1=null;});
    await click('option0');await checklist();
    await click('sound-3');await title('HDMI 1 input format');eq(await page.locator('.dialog .pill').count(),1);await back();
    await page.evaluate(()=>fixture.ignoreChange=true);
    await click('sound-1');await title('Digital Sound Output');await click('option1');await title('Change unconfirmed');
    await click('option1');await checklist();eq((await writes()).length,5);
    await back();eq(await current(),'soundChecklist');
    await start({},1280);await click('nav-diagnostics');await click('soundChecklist');await checklist();
    for(let i=3;i<=6;i++){
      for(const v of ['pcm','bitstream']){
        await click('sound-'+i);await click('option1');await checklist();
        eq((await writes()).at(-1),['inputAudioFormatHDMI'+(i-2),v]);
      }
    }
    await click('sound-0');await title('Sound Out');await click('option1');await checklist();
    eq((await writes()).at(-1),['soundOutput','external_optical']);
    eq(await page.locator('.receiver').innerText(),'Optical selected');
    eq(await page.locator('.receiver .good').count(),1);
    eq(await page.locator(qt('sound-0')+'.matched').count(),1);
    eq(await page.locator(qt('sound-0')+' .note').innerText(),'Choose HDMI (ARC) Device or Optical for your receiver/soundbar.');
    eq(await page.locator(qt('sound-2')+' .optional').count(),1);
    await click('sound-0');await title('Sound Out');
    eq((await page.locator('.dialog').innerText()).includes('HDMI (ARC) Device or Optical'),true);
    await back();
    await click('sound-0');await click('option2');await checklist();eq((await writes()).at(-1),['soundOutput','tv_speaker']);
    eq(await page.locator('.receiver').innerText(),'No passthrough output selected');
    eq(await page.locator('.receiver .warm').count(),1);
    eq(await page.locator(qt('sound-0')+'.matched').count(),0);
    await click('sound-1');await click('option2');await checklist();eq((await writes()).at(-1),['soundOutputDigital','pcm']);
    await click('sound-2');await click('option1');await checklist();eq((await writes()).at(-1),['eArcSupport','off']);
    await start({returnFallback:true,unconfirmed:true});
    await click('nav-diagnostics');await click('soundChecklist');await checklist();
    eq(await page.locator('.receiver').innerText(),'HDMI (ARC) Device selected');
    eq(await page.locator('.receiver .good').count(),1);
    eq(await page.locator(qt('sound-0')+'.matched').count(),1);
    await page.evaluate(()=>fixture.unconfirmed=false);
    await click('sound-2');await click('option1');await checklist();
    eq(await page.locator('.receiver').innerText(),'ARC connected · HDMI 2');
    eq(await page.locator('.receiver .good').count(),1);
    await click('sound-4');await title('HDMI 2 input format');
    eq((await page.locator('.dialog').innerText()).includes('can switch to TV Speaker'),true);
    await click('option1');await checklist();
    eq(await page.locator('.receiver').innerText(),'No passthrough output selected');
    eq((await page.locator('.checklist p').innerText()).includes('Select Sound Out'),true);
    eq(await writes(),[['eArcSupport','off'],['inputAudioFormatHDMI2','pcm']]);
    await start({earcRace:true});
    await click('nav-diagnostics');await click('soundChecklist');await checklist();
    await click('sound-2');await title('eARC Support');
    eq((await page.locator('.dialog').innerText()).includes('switch Sound Out to TV Speaker'),true);
    await click('option1');await checklist();await click('sound-2');await click('option1');await checklist();
    eq(await current(),'sound-0');
    eq((await page.locator('.checklist p').innerText()).includes('Check Sound Out'),true);
    eq(await writes(),[['eArcSupport','off']]);
    eq((await calls()).filter(c=>c==='earcOn').length,1);
    for(const setup of [{root:false},{blocked:true}]){
      await start(setup);await click('nav-diagnostics');await click('soundChecklist');
      await title(setup.blocked?'Check required':'Access required');eq((await calls()).includes('soundRead'),false);eq(await writes(),[]);
    }
    console.log('TV checklist layout, all four HDMI inputs, cancellation, stale values and readback checks passed');
    const openLog=async()=>{
      await click('nav-diagnostics');await checkLayout();
      await click('syslog');await title('Syslog');
    };
    const enterAddress=async(ip,port)=>{
      await click('sys-endpoint');await title('Syslog destination');
      await keys(...ip);
      await keys('ArrowDown',...port);
    };
    const logState=()=>page.evaluate(()=>[fixture.syslogEndpoint,fixture.syslogEnabled,fixture.state,fixture.trace.active]);
    await start({state:'disabled'});
    await openLog();
    eq(await current(),'sys-endpoint');
    await keys('Enter');await title('Syslog destination');
    await keys('ArrowRight','Enter','ArrowDown','Enter','ArrowRight','Enter');
    eq(await page.locator(qt('sys-field-0')+' b').innerText(),'145');
    await back();await title('Syslog');
    eq((await calls()).includes('syslogSave'),false);
    await enterAddress('8.8.8.8','514');
    await click('option1');eq(await page.locator('.invalid').count(),1);await back();
    await enterAddress('192.168.1.10','65536');
    await click('option1');eq(await page.locator('.invalid').count(),1);await back();
    eq((await calls()).includes('syslogSave'),false);
    await enterAddress('192.168.1.10','5514');
    await keys('ArrowDown','ArrowDown','ArrowRight','Enter');
    await title('Syslog');
    eq(await logState(),['192.168.1.10:5514',false,'disabled',false]);
    eq(await current(),'sys-forward');await keys('Enter');await title('Start Syslog?');
    await back();eq((await calls()).includes('syslogStart'),false);
    await keys('Enter','ArrowRight','Enter');await title('Syslog');
    eq(await page.getAttribute(qt('sys-forward'),'aria-checked'),'true');
    eq(await logState(),['192.168.1.10:5514',true,'disabled',false]);
    await click('sys-test');await title('Test message sent');await back();await title('Syslog');
    await enterAddress('10.0.0.22','1234');await click('option1');await title('Switch Syslog server?');
    await back();eq(await logState(),['192.168.1.10:5514',true,'disabled',false]);
    await enterAddress('10.0.0.22','1234');await click('option1');await click('option1');await title('Syslog');
    eq(await logState(),['10.0.0.22:1234',true,'disabled',false]);
    await click('sys-forward');
    await page.waitForSelector(qt('sys-forward')+'[aria-checked=false]');
    eq(await logState(),['10.0.0.22:1234',false,'disabled',false]);
    eq(await page.locator(qt('sys-test')).count(),0);
    await back();await idle();await openLog();
    eq(await page.locator(qt('sys-endpoint')+' .value').innerText(),'10.0.0.22:1234');
    eq((await calls()).filter(c=>['disable','enable','verboseOn','verboseOff'].includes(c)),[]);
    await start({state:'loaded',mode:'manual',syslogEnabled:true,syslogEndpoint:'192.168.255.254:65535',
      trace:{active:true,events:[]},fail:'syslogTest',reason:'syslog send failed'},1280);
    await openLog();await click('sys-test');await title('Test message failed');await back();await title('Syslog');
    await click('sys-forward');await page.waitForSelector(qt('sys-forward')+'[aria-checked=false]');
    eq(await logState(),['192.168.255.254:65535',false,'loaded',true]);
    await click('sys-endpoint');await title('Syslog destination');
    await click('sys-clear');await click('sys-digit-0');await click('sys-digit-9');
    eq(await page.locator(qt('sys-field-0')+' b').innerText(),'1.');
    await back();await back();await idle();
    await start({state:'disabled',fail:'syslogStatus'});await click('nav-diagnostics');await click('syslog');await title('Check Syslog');
    for(const [setup,heading] of [[{root:false},'Access required'],[{},'Install audio software']]){
      await start(setup);await click('nav-diagnostics');await click('syslog');await title(heading);
      eq((await calls()).some(c=>c.startsWith('syslog')),false);
    }
    console.log('Syslog save, start, stop, switching, failure handling and remote navigation passed');
    await start({},1920,false);await heading('Service unavailable');
    eq(errors,[]);
    console.log(checks+' assertions passed on the packaged UI');
  } catch(e) {
    console.error('errors',errors.slice(-5));
    if(page)console.error((await page.locator('body').innerText()).slice(-600));
    throw e;
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
