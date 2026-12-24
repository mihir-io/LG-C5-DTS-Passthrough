'use strict';
(() => {
  const $=id=>document.getElementById(id);
  const app=$('app'), modal=$('modal'), live=$('live');
  const labels={overview:'Overview',startup:'Startup',diagnostics:'Diagnostics',manage:'Manage',about:'About'};
  const modes={powerOn:'At power on',firstStream:'First DTS stream'};
  const version='0.1.20';
  const formats='Pass DTS core over eARC, ARC or Optical.\nDTS-HD Master Audio requires eARC.';
  const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const safeMode=mode=>mode==='first-stream'?'firstStream':'powerOn';
  const s={tab:'overview',page:'loading',tv:{},status:{},choice:'powerOn',root:false,
    trace:{active:false,events:[]},checked:null,reading:false,pending:false};
  let focusBefore='', closeAction=null, dialogActions={}, toastTimer, refreshTimer, quietTimer;
  const active=()=>!!s.status.mode && !['restore_pending','disabling','recovery_required','check_required'].includes(s.status.state);
  const installed=()=>!!s.status.installed;
  const needsHelp=()=>['fault','inconsistent','older','recovery','pending'].includes(s.page);
  const modeName=()=>modes[s.choice];
  const key=()=>document.activeElement?.dataset.key;
  const button=(id,cls,body,attrs='')=>`<button class="${cls}" data-key="${id}" type="button" ${attrs}>${body}</button>`;
  const pill=(id,label,glyph='',cls='')=>button(id,'pill '+cls,(glyph?icon(glyph):'')+escape(label));
  const badge=(label,glyph='check',cls='good')=>`<div class="badge ${cls}">${icon(glyph)}${escape(label)}</div>`;
  const note=(text,glyph='about')=>`<div class="summary">${icon(glyph)}<span>${escape(text)}</span></div>`;
  const pair=(label,value,mono=false)=>`<div class="datum"><span>${escape(label)}</span><b class="${mono?'mono':''}">${escape(value??'Unknown')}</b></div>`;
  const txt=value=>`<p>${escape(value)}</p>`;
  function row(id,glyph,label,detail,value='',type='') {
    const radio=type==='radio', toggle=type==='switch';
    const selected=radio?id===s.choice:!!s.trace.active;
    const tail=radio||toggle?`<div class="${type} ${selected?'on':''}"></div>`:`<span class="chev">${icon('right')}</span>`;
    const body=icon(glyph)+`<span class="text"><span class="label">${escape(label)}</span>
      <span class="note">${escape(detail)}</span></span><span class="rowEnd">
      ${value?`<span class="value">${escape(value)}</span>`:''}${tail}</span>`;
    return button(id,'row '+(type==='danger'?'danger':''),body,
      radio||toggle?`role="${type}" aria-checked="${selected}"`:'');
  }
  function screen(title,intro,rows,info='',cls='') {
    return `<div class="page ${cls}"><h1>${escape(title)}</h1><p class="intro">${escape(intro)}</p>
      <div class="rows" ${cls==='mode'?'role="radiogroup" aria-label="Startup mode"':''}>${rows}</div>${info}</div>`;
  }

  function headline() {
    const wait=badge('Checking the TV','refresh','busy');
    const warning=text=>badge(text,'alert','warm');
    switch(s.page) {
      case 'loading': return [wait,'Getting ready','Checking the local service and looking for an existing installation.'];
      case 'permission': return [badge('Service permission','shield','warm'),'Allow TV access',
        'Authorize the audio service through Homebrew Channel. After an app update, you may need to grant access again.',['permission','Review access','shield']];
      case 'fault': return [warning('Check required'),'Service unavailable',
        'Check Homebrew Channel and the audio service, then try again. No settings will change.',['retry','Try again','refresh']];
      case 'blocked': return [warning('Compatibility check'),'Setup unavailable',
        'This TV did not pass all the checks for this build. Review the details before sharing a report.',['compatibility','See details','about']];
      case 'inconsistent': return [warning('Check required'),'Review installation',
        'Some files could not be verified. Setup is paused to protect your original HDMI setting.',['recovery','Review details','shield']];
      case 'older': return [warning('Previous installation'),'Restore the TV',
        'A previous version is installed. Restore the original HDMI setting before installing this version.',['uninstall','Restore options','restore']];
      case 'recovery': return [warning('Recovery required'),'Restore the TV',
        'The last session ended without a confirmed shutdown. Restore the HDMI setting before enabling DTS again.',['disable','Restore setting','restore']];
      case 'pending': return [warning('Restore incomplete'),'Restoration pending',
        'The driver may already be off. Stop playback and retry to finish restoring all four HDMI inputs.',['disable','Retry restore','refresh']];
      case 'ready': return [badge('Compatibility verified'),'Ready to install',
        formats,['install','Install','install']];
      case 'disabled': return [badge('Installed','check'),'DTS is off',
        'Enable passthrough to send DTS audio to your receiver/soundbar. You can restore the original setting at any time.',['enable','Enable DTS','startup']];
      case 'active': {
        const state=s.status.state;
        const status=state==='loaded'?'Driver loaded':state==='waiting'?
          (s.choice==='firstStream'?'Listening for DTS':'Waiting for HDMI'):state==='armed'?'Startup requested':'Checking audio';
        const desc=state==='loaded'?formats:
          state==='armed'?'The driver has not loaded yet. Return to HDMI playback or check the status in Diagnostics.':
          s.choice==='firstStream'?'The driver loads on the first DTS stream. You may hear a few seconds of silence.':
          'The driver will load when the HDMI audio path is ready. Return to an HDMI input to start playback.';
        return [badge(status,state==='loaded'?'check':'audio'),'DTS is enabled',desc,['disable','Disable DTS','startup']];
      }
    }
  }
  function overview() {
    const [flag,title,description,action]=headline();
    const summary=s.page==='blocked'||s.page==='permission'||needsHelp()||s.page==='loading';
    const rows=summary?
      row('compatibility','tv','TV compatibility','Review the supported model and software version.',s.tv.version||'')+
      row('report','page','Support report','Preview technical details before sharing.'):
      row('startupMenu','startup','Startup mode','Choose when the TV loads the audio driver.',modeName())+
      row('formats','port','Audio outputs','Automatic startup currently requires eARC.','eARC / ARC / Optical');
    return `<div class="hero"><div class="heroCopy">${flag}<h1>${title}</h1>${txt(description)}<div class="actions">${action?pill(...action,'primary'):''}</div></div></div>
      <h2 class="section">${summary?'TV information':'Audio settings'}</h2><div class="rows">${rows}</div>`;
  }
  function content() {
    switch(s.tab) {
      case 'startup': return screen('Startup mode','Choose when the TV loads the DTS driver. Both modes keep it available for later tracks.',
        row('powerOn','startup','At power on','Load as soon as the HDMI audio path is ready. This usually shortens the wait for sound.','','radio')+
        row('firstStream','audio','First DTS stream','Wait until the first DTS track plays. You may hear a few seconds of silence while the driver loads.','','radio'),
        note(active()?'Changing modes requires a quiet audio path. You’ll confirm before the current driver is disabled.':
          'This selection applies when you enable DTS. Until then it lasts only while the app is open.'),'mode');
      case 'diagnostics': return screen('Diagnostics','Check your TV settings, review recent activity or create a support report.',
        row('soundChecklist','check','TV sound checklist','Check Sound Out, Pass Through, eARC and HDMI input formats.')+
        row('compatibility','tv','TV compatibility','Check the firmware, audio service and driver status.')+
        row('report','qr','Support report','Preview device details and any events still in memory.')+
        row('trace','diagnostics','Verbose logging','Record events in memory for up to 15 minutes or 16 KiB.',s.trace.active?'On':'Off','switch')+
        row('events','list','Event history','Review or clear the last diagnostic session.'),'','diagnostics');
      case 'manage': {
        let rows='';
        if(installed()) {
          rows+=row('receipt','page','Installation receipt','View managed files and the original HDMI setting.');
          if(s.page==='disabled') rows+=row('enable','startup','Enable DTS','Activate passthrough using your selected startup mode.',modeName());
          else rows+=row('disable','startup',active()?'Disable DTS':'Restore HDMI setting','Keep the software installed and restore the saved value.');
          if(s.page==='active' && ['loaded','waiting'].includes(s.status.state))
            rows+=row('hdmiBadges','port','Refresh HDMI badges','Reopen an input if the HDMI details panel is missing DTS or DTS-HD.');
          rows+=row('uninstall','bin','Restore TV and uninstall','Restore the original setting and remove the audio software.','','danger');
        } else if (s.page==='ready') rows+=row('install','install','Install audio software','Save your original HDMI setting. DTS stays off until enabled.');
        else if(s.page==='permission') rows+=row('permission','shield','Review access','Authorize the local service through Homebrew Channel.');
        else rows+=row('compatibility','shield','Review setup','Check device requirements and recovery information.');
        rows+=row('retry','refresh','Refresh status','Read the current installation and driver state.');
        return screen('Manage',installed()?'Restore the TV here before removing the app from Homebrew Channel.':'The audio driver and startup entry are installed separately from this app.',rows);
      }
      case 'about': return screen('About','DTS Passthrough   ·   Version '+version,
        row('formats','port','Audio formats','Check which connections this release supports.')+
        row('privacy','shield','Privacy and storage','Learn what the app saves and what a report contains.')+
        row('credits','box','Software credits','Project details and open-source licenses.'),
        note('An independent Homebrew app for a tested LG C5 build. It is not affiliated with LG or DTS.'));
      default: return overview();
    }
  }
  function resize() {
    const f=Math.min(innerWidth/1920,innerHeight/1080);
    $('screen').style.transform=`translate(${(innerWidth-1920*f)/2}px,${(innerHeight-1080*f)/2}px) scale(${f})`;
  }
  function buttons(parent) { return [...parent.querySelectorAll('button')]; }
  function focus(id) {
    const area=modal.firstChild?modal:app;
    const node=buttons(area).find(el=>el.dataset.key===id)||area.querySelector('main button')||area.querySelector('button');
    if(node) node.focus({preventScroll:true});
  }
  function render(id=key()) {
    let nav='';
    for(const [name,title] of Object.entries(labels)) nav+=button('nav-'+name,'navitem '+name,
      icon(name)+title+(name==='about'?'<span class="muted">v'+version+'</span>':''),
      s.tab===name?'aria-current="page"':'');
    const tv=s.tv.name?icon('tv')+escape(s.tv.name)+(s.tv.version?'<i></i><span>'+escape(s.tv.version)+'</span>':''):'';
    app.innerHTML=`<header><div class="brand"><img src="dts.svg" alt="DTS"> Passthrough</div>
      <div class="tv">${tv}${button('close','close',icon('close'),'aria-label="Close app"')}</div></header>
      <div class="layout"><nav aria-label="Settings">${nav}</nav><main>${content()}</main></div>`;
    if(!modal.firstChild) focus(id);
  }
  function showTab(name,stay=false) { s.tab=name; render(stay?'nav-'+name:null); }
  function toast(text) {
    clearTimeout(toastTimer); live.textContent=text;
    toastTimer=setTimeout(()=>live.textContent='',3500);
  }
  function dismiss() {
    modal.innerHTML=''; app.removeAttribute('inert'); app.removeAttribute('aria-hidden');
    closeAction=null; dialogActions={}; focus(focusBefore);
  }
  function dialog(title,body,choices=[],options={}) {
    if(!modal.firstChild) focusBefore=key();
    app.setAttribute('inert',''); app.setAttribute('aria-hidden','true');
    live.textContent='';
    closeAction=options.lock?null:(options.back||dismiss);
    dialogActions=Object.fromEntries(options.rows||[]);
    const actions=choices.map(([label,fn,style],index)=>{
      const id='option'+index;
      dialogActions[id]=fn;
      return pill(id,label,'',style||'');
    }).join('');
    modal.innerHTML=`<section class="dialog ${options.cls||''}" role="dialog" aria-modal="true" aria-labelledby="title">
      <div><h2 id="title">${escape(title)}</h2>${body}<div class="actions">${actions}</div></div>${options.extra||''}</section>`;
    if(actions) focus('option'+(options.initial||0));
    else { modal.tabIndex=-1;modal.focus(); }
  }
  const info=(title,description,options={})=>dialog(title,description,[['Close',dismiss]],options);
  const working=(title,description)=>dialog(title,badge(description,'refresh','busy'),[],{lock:true});
  const confirm=(title,message,label,fn,danger=false)=>dialog(title,txt(message),[['Cancel',dismiss],[label,fn,danger?'danger':'primary']]);

  const reasons={
    'unsupported television or firmware':'The TV model or firmware differs from the tested build.',
    'local TV service required':'This action needs Homebrew access and temporary memory on the TV.',
    'Homebrew permission required':'Homebrew Channel has not granted access to this service.',
    'wrong C5 software':'The kernel or audio interface differs from the tested version.',
    'different kernel build':'The TV’s kernel build does not match the supported version.',
    'changed stock module':'A stock TV module differs from the supported build.',
    'model or driver changed':'The HDMI setting, saved configuration or driver state differs from the expected starting point.',
    'installation receipt missing or changed':'The installation receipt could not be verified. Keep the current files for recovery.',
    'model restoration not confirmed':'The original HDMI setting could not be verified. Keep the receipt and retry restoration.',
    'eARC restoration pending':'The TV could not confirm eARC. Keep the receiver/soundbar on and connected. Leave this app open and retry the restore.',
    'HDMI restoration pending':'The TV could not confirm all four HDMI profiles. Even an unused input can still advertise DTS. Keep this app installed and retry with playback stopped and the receiver/soundbar on.',
    'driver still present':'The driver is still in use. Stop playback and retry.',
    'Busy':'The TV is still finishing an operation. Wait a moment and refresh status.',
    'installer busy or different filesystem':'The installer may be busy. Wait for other operations to finish and refresh. If this continues, check the installation in Diagnostics.',
    'No reply':'The service did not reply in time. Check the current status before trying again.',
    'No webOS service bus':'Open the installed app on a supported webOS TV.',
    'Request denied':'The service could not verify which app made the request.',
    'panel not attached':'The HDMI panel is unavailable on this build. Audio can still work.',
    'HDMI reader not confirmed':'The TV did not confirm that the HDMI panel read the badge data. Audio can still work. Retry from Manage when the input is ready.',
    'panel observation unavailable':'The TV could not verify the badge reader. Your audio settings are unchanged.',
    'HDMI app still open':'The TV kept its previous HDMI panel open. Leave this app open and retry the refresh.',
    'DTS is not ready':'Wait until the driver is loaded or listening for a DTS stream.',
    'preload not paused':'The TV could not start a fresh HDMI panel. No sound settings were changed.',
    'preload restore not confirmed':'LG panel preloading could not be verified. Restart the TV before retrying.',
    'check HDMI return port':'Check the receiver/soundbar connection and refresh the TV status.',
    'settings read failed':'LG did not return the current sound settings.',
    'sound settings changed':'The TV settings changed while the app was checking them.',
    'sound setting unconfirmed':'The TV did not confirm the new value.',
    'unavailable sound setting':'This option is unavailable for the current input or output.',
    'open the audio app':'Keep DTS Passthrough in the foreground to change a TV preference.',
    'unstable audio state':'Wait for the current startup or recovery to finish, then try again.',
    'LG operation declined':'LG declined the request. Check the selected audio output.',
    'Controller unavailable or release mismatch':'The audio software is unavailable or the installed version differs from this app.'
  };
  const human=reason=>reasons[reason]||'The TV could not verify the requested operation. Check the installation and create a support report if needed.';
  async function readState() {
    const root=await TV.probe();
    s.root=root;
    if(!root) {s.status={};s.page='permission';return;}
    const d=await TV.request('status'); // Always before fresh-install eligibility.
    s.status=d;
    if(!d.installed) {
      if(d.state!=='not_installed') {s.page='inconsistent';return;}
      s.checked=await TV.request('check');
      s.page=s.checked.eligible===true?'ready':'blocked';
      return;
    }
    if(d.mode) s.choice=safeMode(d.mode);
    if(d.filesMatch!==true) s.page='inconsistent';
    else if(!d.sameRelease) s.page='older';
    else if(d.state==='disabled') s.page='disabled';
    else if(['disabling','restore_pending'].includes(d.state)) s.page='pending';
    else if(active()) s.page='active';
    else s.page='recovery';
  }
  async function refresh(force=false) {
    if(s.reading||s.pending||(!force&&modal.firstChild)) return;
    s.reading=true;
    const old=JSON.stringify([s.status,s.trace.active,s.page,s.tv,s.choice]);
    const initial=s.page==='loading';
    try {
      if(!s.tv.name) s.tv=await TV.identity();
      await readState();
      if(s.root && (initial||force||s.tab==='diagnostics')) {
        try {s.trace=await TV.request('verboseShow');} catch(_){s.trace={active:false,events:[]};}
      }
      s.reason='';
    } catch(e) {
      s.reason=e.message;
      s.page=s.root?'inconsistent':'fault';
    } finally {
      s.reading=false;
      if(force||old!==JSON.stringify([s.status,s.trace.active,s.page,s.tv,s.choice]))
        render(initial&&s.tab==='overview'?null:key());
    }
  }
  async function query(method,title,fn) {
    if(s.pending) return;
    s.pending=true;
    working(title,'Reading from the TV');
    try { const data=await TV.request(method); fn(data); }
    catch(e){info('Couldn’t read the TV',txt(human(e.message)));}
    finally {s.pending=false;}
  }
  function showError(e,statusOnly=false) {
    clearTimeout(quietTimer);
    dialog(statusOnly?'Couldn’t confirm status':'Couldn’t finish',
      statusOnly?txt('The service accepted the request. Refresh to check the current state without repeating the action.'):
        txt(human(e.message))+txt('Refresh the status before making another change.'),
      [['Close',dismiss],['Refresh',()=>{dismiss();refresh(true);}]]);
  }
  async function verifyChange() {
    // The grant or change has already succeeded. Another controller may
    // briefly own the installation lock. Retry only the read-only check.
    for(let attempt=0;attempt<2;attempt++) {
      try { await readState();return true; }
      catch(e) {
        if(attempt===0) continue;
        s.page=s.root?'inconsistent':'fault';
        s.reason=e.message;
        render();
        showError(e,true);
      }
    }
    return false;
  }
  // The controller can skip phases or repeat a reason across several polls.
  const restorePhases={
    starting:['startup','Sending the stop request','The TV will stop DTS and restore your saved HDMI setting.'],
    detaching:['port','Closing the HDMI session','The TV is closing the previous HDMI input in the background. You can stay in this app.'],
    checking:['audio','Checking the audio path','The TV is checking that audio stays idle before it releases the driver.'],
    restoring:['restore','Restoring HDMI settings','The driver is off. The TV is checking all four HDMI inputs and restoring eARC if needed.'],
    decoder:['play','Waiting for playback to stop','The audio decoder is still active. Stop playback on your HDMI source to continue.'],
    power:['standby','Waiting for the TV to wake','Leave the TV on and keep this app open while the TV finishes waking up.'],
    unconfirmed:['diagnostics','Waiting for audio status','If playback has stopped and this message stays on screen, create a support report in Diagnostics.'],
    waiting:['refresh','Waiting for driver release','Stop playback if it is still running. The TV will keep checking until it can safely release the driver.']
  };
  function restoreCaption(reason) {
    const [glyph,phase,detail]=restorePhases[reason];
    return badge(phase,glyph,'phase')+txt(detail);
  }
  function restoreProgress(title) {
    const pause=()=>{
      if(s.pending) return;
      clearTimeout(quietTimer);
      dismiss();
      refresh(true);
    };
    let current='starting';
    dialog(title,`<div class="status" role="status" aria-atomic="true">${restoreCaption(current)}</div>`,
      [['Check later',pause]],{back:pause,cls:'restore'});
    const status=modal.querySelector('.status');
    const later=modal.querySelector('.actions button');
    later.insertAdjacentHTML('beforebegin','<span class="muted">Keep this app open to finish, or return to Manage later.</span>');
    return {
      pause,
      busy(){later.setAttribute('aria-disabled','true');},
      wait(reason) {
        later.removeAttribute('aria-disabled');
        const next=Object.hasOwn(restorePhases,reason)?reason:'waiting';
        if(current===next) return;
        current=next;
        status.innerHTML=restoreCaption(next);
      }
    };
  }
  async function change(method,nextMode,progress) {
    if(s.pending) return;
    if(s.reading){toast('Checking status. Try again in a moment.');return;}
    s.pending=true;
    const title={grant:'Requesting access',install:'Installing audio software',powerOn:'Enabling DTS',
      firstStream:'Enabling DTS',disable:'Disabling DTS',uninstall:'Restoring your TV',
      verboseOn:'Starting diagnostics',verboseOff:'Stopping logging',verboseClear:'Clearing event history'}[method];
    // Keep the same modal, remote focus and phase while the service is
    // responding. A retry is not a new phase.
    if(method==='disable'||method==='uninstall') {
      progress??=restoreProgress(nextMode?'Changing startup mode':title);
      progress.busy();
    } else working(title,method==='grant'?'Waiting for Homebrew Channel':'Waiting for the local service');
    let again=false;
    try {
      if(method==='grant') await TV.grant();
      else {
        const result=await TV.request(method);
        if(progress) {
          if(result.complete===false && result.retryAfterQuiet===true) {
            progress.wait(result.waitReason);
            again=true;
            quietTimer=setTimeout(()=>{
              if(document.hidden) progress.pause();
              else change(method,nextMode,progress);
            },3500);
            return;
          }
          if(result.complete!==true || result.hdmiProfilesVerified!==true) throw Error('HDMI restoration pending');
          if(nextMode) {
            working('Changing startup mode','Verifying the previous mode is off');
            const state=await TV.request('status');
            if(!state.installed || state.state!=='disabled' || !state.filesMatch || !state.sameRelease) throw Error('Incomplete');
            await TV.request(nextMode);
            s.choice=nextMode;
          }
        }
      }
      if(method==='verboseOn'||method==='verboseOff'||method==='verboseClear') s.trace=await TV.request('verboseShow');
      if(!await verifyChange()) return;
      render();
      if(method==='uninstall') {
        if(installed()||s.page==='inconsistent') throw Error('Incomplete');
        s.trace={active:false,events:[]};
        info('Audio software removed',txt('The TV’s original HDMI setting is restored. All four HDMI profiles were verified.')+
          txt('You can now remove this app from Homebrew Channel.'));
      } else if(method==='install') {
        if(s.page!=='disabled') throw Error('Incomplete');
        dialog('Installation complete',txt('Your original HDMI setting is saved. DTS remains off until you enable it.')+
          pair('Startup mode',modeName()),[['Done',dismiss],['Enable DTS',()=>{dismiss();act('enable');},'primary']]);
      } else if(!document.hidden && s.page==='active' && (nextMode || ['powerOn','firstStream'].includes(method))) {
        // Audio has already been enabled. A hidden panel that fails to
        // preload must never trigger a second activation or a visible launch.
        working('DTS enabled','Refreshing all four HDMI panels in the background');
        let ready=false;
        try {
          const result=await TV.request('prepareBadges');
          ready=result.complete===true;
        } catch(_) { /* Manual refresh remains available. */ }
        dismiss();
        if(!document.hidden) toast(ready?'HDMI panels refreshed':'For missing badges, use Refresh HDMI badges in Manage.');
      } else {
        dismiss();
        toast(nextMode?'Startup mode updated':({grant:'Access verified',powerOn:'Startup requested',firstStream:'Startup requested',
          disable:'HDMI setting restored and all four inputs verified',verboseOn:'Verbose logging on',verboseOff:'Logging stopped. Events kept in memory.',verboseClear:'Event history cleared'}[method]));
      }
    } catch(e) {
      try {await readState();} catch(_) {s.page='inconsistent';}
      render();showError(e);
    } finally {
      s.pending=false;
      if(!again) clearTimeout(quietTimer);
    }
  }
  const traceStatus=state=>({recording:'Recording',stopped:'Stopped',full:'Size limit reached',expired:'Time limit reached'})[state]||'Off';
  function traceEvents(data,page=0) {
    const events=(data.events||[]).slice().reverse();
    const rows=events.slice(page*6,page*6+6);
    const names={recording_started:'Recording started',enabled:'DTS enabled',listening:'Listening for a signal',claimed:'Load permission used',audit_complete:'Driver checks passed',
      loaded:'Driver loaded',verified:'Audio path verified',standby:'Startup permission renewed',awake:'TV awake',retired:'Driver released',
      standby_power:'Waiting for Active Standby',standby_audio:'Standby audio path still busy',standby_read:'Standby reading unavailable',
      standby_sampling:'Checking quiet audio in standby',standby_clock:'HDMI clock changed in standby',standby_changed:'Standby audio state changed',
      standby_gap:'Gap in standby observations',standby_ready:'Standby audio stable',standby_released:'Waiting for shutdown acknowledgement',
      standby_ack:'Shutdown acknowledged',
      boot_unconfirmed:'Previous shutdown unconfirmed',owner_failed:'Driver owner cycle failed',
      health_failed:'Driver health check failed',release_failed:'Driver release unconfirmed',
      ack_failed:'Shutdown acknowledgement failed',rearm_failed:'Startup permission renewal failed',
      power_hint:'Power notification received',power_fallback:'Using power polling',
      profile_requested:'Requested an HDMI audio update',profile_verified:'Verified the updated HDMI profile',
      profile_unconfirmed:'HDMI profile update unconfirmed',profile_suppressed:'Prevented a repeated HDMI reset',
      model_restored:'Original HDMI setting restored',disable_requested:'Disable requested',stopped:'Supervisor stopped',refused:'Operation declined'};
    const controls=[['Close',dismiss]];
    if(page>0) controls.push(['Newer',()=>traceEvents(data,page-1)]);
    if((page+1)*6<events.length) controls.push(['Older',()=>traceEvents(data,page+1)]);
    if(events.length||data.active) controls.push(['Clear',()=>{dismiss();act('erase');}]);
    dialog('Event history',txt(events.length?traceStatus(data.status)+' · Newest first. Support reports include these events.':
      data.active?'No events yet. Start playback to record changes.':'Turn on verbose logging to record driver events in memory.')+
      rows.map(e=>pair((e.elapsed_ms/1000).toFixed(2)+' s',names[e.event]||'Event')).join(''),controls,{cls:'wide'});
  }
  function receipt(data,page=0) {
    const d=data.installation,a=d.activation,entries=[
      ['Original HDMI value',a.before],['Value when enabled',a.enabled],
      ['Startup mode',data.activation?modes[safeMode(data.activation.mode)]:'Disabled'],
      ['File checks',data.filesMatch?'Verified':'Review needed'],
      ['Receipt',d.receipt],['Setting',a.setting]];
    for(const item of d.files) entries.push([item.mode,item.path],['SHA-256',item.sha256,true]);
    entries.push(['State records',a.stateFiles.join(', ')],['Directories',d.directories.join(', ')],
      ['Temporary trace',d.runtime.temporaryDiagnostics],['Driver',d.runtime.module]);
    const controls=[['Close',dismiss]];
    if(page) controls.push(['Previous',()=>receipt(data,page-1)]);
    if((page+1)*6<entries.length) controls.push(['Next',()=>receipt(data,page+1)]);
    dialog('Installation receipt',txt('Managed files are relative to /var/lib/webosbrew. The original value is kept until removal succeeds.')+
      entries.slice(page*6,page*6+6).map(r=>pair(...r)).join(''),controls,{cls:'wide'});
  }
  function report(data) {
    const all=Report.parts(data);
    function qr(i) {
      const controls=[['Back',preview]];
      if(i) controls.push(['Previous',()=>qr(i-1)]);
      if(i+1<all.length) controls.push(['Next',()=>qr(i+1)]);
      dialog(all.length>1?'Report '+(i+1)+' of '+all.length:'Transfer report',
        txt('Scan with a phone to copy the report as text. Save it as a note or share the text with the developer.')+
        txt(all.length>1?'Scan each part in order. Keep the part numbers.':'The code contains the report itself. No web link or automatic upload is involved.'),
        controls,{back:preview,cls:'qrbox',extra:'<canvas id="qr" aria-label="Support report QR code"></canvas>'});
      Report.paint($('qr'),all[i]);
    }
    function preview() {
      const files=[...data.stockModules,...data.audioLibraries];
      const n=data.verbose?.events.length||0;
      const summary=data.verboseUnavailable?'Unavailable · omitted':n?n+(n===1?' event':' events')+' · '+traceStatus(data.verbose.status):'No events in memory';
      dialog('Support report',txt('Includes software versions, system checks, file fingerprints and any events in memory. No serial numbers, network addresses, firmware or system logs.')+
        pair('Model',data.platform.model)+pair('Firmware',data.platform.firmware)+pair('Kernel version',data.platform.kernelVersion)+
        pair('Files identified',files.filter(f=>f.fingerprint).length+' of '+files.length)+
        pair('Kernel build',data.kernelBuildMatches===null?'Unknown':data.kernelBuildMatches?'Matches reference':'Different build')+
        pair('Event history',summary),
        [['Close',dismiss],['View details',()=>detail(0)],['Show QR code',()=>qr(0),'primary']],{cls:'wide'});
    }
    const list=[...(data.verbose?.events||[]).map(e=>[e.elapsed_ms+' ms',e.event]),
      ...Object.entries(data.platform),...Object.entries(data.interfaces),
      ...Object.entries(data).filter(([,value])=>typeof value!=='object'||value===null),
      ...[...data.stockModules,...data.audioLibraries].map(f=>[f.name,f.fingerprint?f.fingerprint.sha256:'Unavailable'])];
    function detail(i) {
      const actions=[['Back',preview]];
      if(i) actions.push(['Previous',()=>detail(i-1)]);
      if(i*6+6<list.length) actions.push(['Next',()=>detail(i+1)]);
      dialog('Report details',list.slice(i*6,i*6+6).map(([k,v])=>pair(k,typeof v==='boolean'?(v?'Yes':'No'):v,typeof v==='string'&&v.length===64)).join(''),actions,{back:preview,cls:'wide'});
    }
    preview();
  }

  function chooseBadgeInput({returnPort}) {
    if(![1,2,3,4].includes(returnPort)) {
      info('Check HDMI connection',txt('The TV has not identified its audio return port. Check the receiver/soundbar connection and try again.'));
      return;
    }
    const options=[['Cancel',dismiss]];
    for(const port of [1,2,3,4].filter(p=>p!==returnPort)) {
      const input='HDMI '+port;
      options.push([input,()=>confirm('Reopen '+input+'?',
        'The TV will close the background panel and switch to '+input+'. Picture and sound may pause briefly. App preloading may pause for up to four seconds. No audio settings will change.',
        'Open '+input, async()=>{
          if(s.pending) return;
          s.pending=true;
          working('Opening '+input,'Refreshing HDMI details');
          try {
            const data=await TV.request('badgeHdmi'+port);
            if(!data.requested || !data.readerObserved) throw Error('HDMI reader not confirmed');
            dismiss();
          } catch(e) {showError(e);}
          finally {s.pending=false;}
        })]);
    }
    dialog('Refresh HDMI badges',txt(
      'Choose the source with a missing badge. The TV will reopen it and check that the panel reads the badge data.')+
      txt('HDMI '+returnPort+' is reserved for audio return.'),options,{cls:'wide'});
  }
  const openSound=soundChecklist({dialog,button,icon,badge,txt,escape,working,focus,dismiss,request:TV.request,human});
  function act(id) {
    if(s.pending) return;
    if(modal.firstChild) { if(dialogActions[id]) dialogActions[id](); return; }
    if(!id) return;
    if(id.startsWith('nav-')) { showTab(id.slice(4)); return; }
    switch(id) {
      case 'close': confirm('Close DTS Passthrough?', 'Closing this app leaves your current audio settings in place.', 'Close app',()=>window.close());break;
      case 'retry': refresh(true);break;
      case 'startupMenu': showTab('startup'); break;
      case 'hdmiBadges':
        if(s.root && s.page==='active') query('soundRead','Checking inputs',chooseBadgeInput);
        break;
      case 'soundChecklist':
        if(!s.root) {info('Access required',txt('Review access on Overview to read and change the TV’s sound settings.'));break;}
        if(s.page==='blocked'||needsHelp()) {info('Check required',txt('Review compatibility and any recovery steps on Overview before changing TV preferences.'));break;}
        if(s.reading||s.page==='loading'){toast('Checking the TV. Please try again in a moment.');return;}
        openSound();break;
      case 'permission':
        confirm('Allow TV access?', 'Homebrew Channel will give the local service administrator access to check this TV, manage the driver and change sound settings you select. Granting access alone leaves the driver and settings unchanged.', 'Allow access',()=>change('grant')); break;
      case 'install':
        confirm('Install audio software?', 'This adds the driver, supervisor and startup entry to the TV. An installation receipt saves the original HDMI setting. DTS stays off until you enable it.', 'Install',()=>change('install'));break;
      case 'enable':
        confirm('Enable DTS?', 'Startup mode  ·  '+modeName()+'\n\nThe TV will save TrueHD+dts and load the driver when ready. HDMI sources may briefly reconnect when the app repairs missing formats. Disable DTS to restore the original setting.', 'Enable DTS',()=>change(s.choice));break;
      case 'powerOn': case 'firstStream':
        if(active() && id!==s.choice) {
          if(needsHelp()){toast('Restore the previous installation in Manage first.');return;}
          confirm('Change startup mode?', 'The driver will stop safely, restore your saved HDMI setting, then enable DTS with the new mode. HDMI and eARC may briefly reconnect.\n\nNew mode  ·  '+modes[id], 'Change mode',()=>change('disable',id));
        } else if(!active()) {
          s.choice=id;render(id);toast('Selected for the next activation');
        } else toast('This mode is already selected');
        break;
      case 'disable': case 'uninstall': {
        const remove=id==='uninstall';
        query('receipt','Checking installation',data=>{
          const before=data.installation.activation.before;
          const what=remove?'Remove the startup entry, supervisor, driver and receipt. You can then remove this app in Homebrew Channel.':'Keep the software and receipt so you can enable DTS later.';
          confirm(remove?'Restore TV and uninstall?':'Restore HDMI setting?',
            'Stop DTS, restore '+before+' and verify all four inputs. The previous HDMI viewer may close. HDMI and eARC may reconnect briefly. The app will restore HDMI sound if needed.\n\n'+what,
            remove?'Restore and uninstall':'Restore',()=>change(id),remove);
        });
        break;
      }
      case 'compatibility': case 'recovery': {
        const description=s.reason?human(s.reason):s.page==='blocked'?human(s.checked?.reason):
          s.page==='permission'?'Allow access on Overview to run the full check.':s.page==='inconsistent'?'The TV needs a valid receipt and the original files to complete recovery. Keep existing files in place.':
          s.page==='ready'?'This TV passed initial checks. The driver checks the audio path again before loading.':
          'The first release supports the tested LG OLED77C5PUA on firmware 33.31.69. Driver status alone cannot confirm sound at your receiver/soundbar.';
        const names={loaded:'Driver loaded',disabled:'Disabled',armed:'Startup requested',waiting:'Listening',recovery_required:'Recovery required',
          restore_pending:'Restore pending',disabling:'Disabling',starting_or_releasing:'Starting or releasing',check_required:'Check required'};
        dialog('TV compatibility',txt(description)+pair('TV model',s.tv.name||'Unavailable')+
          pair('Software version',s.tv.version||'Unavailable')+pair('Supported build','OLED77C5PUA  ·  33.31.69')+
          pair('Audio software',names[s.status.state]||(s.status.state==='not_installed'?'Not installed':'Unavailable'))+
          pair('HDMI audio',({dts:'DTS',dts_hd:'DTS-HD',pcm:'PCM',dolby:'Dolby'})[s.status.hdmiInput]||'No current reading'),
          [['Close',dismiss],['Support report',()=>{dismiss();act('report');}]],{cls:'wide'});break;
      }
      case 'formats':
        info('Audio outputs',txt('Use a DTS-compatible receiver/soundbar. Automatic startup in this version requires an eARC connection.')+
          pair('HDMI eARC','DTS core and DTS-HD Master Audio')+
          pair('HDMI ARC','DTS core only')+pair('Optical','DTS core only')+
          pair('HDMI input format','Bitstream')+pair('Digital sound output','Pass Through')+
          pair('eARC support','On for eARC')+
          note('Choose passthrough on your player. For ARC or Optical, the player must send DTS core.'),{cls:'wide'});break;
      case 'receipt':query('receipt','Installation receipt',receipt);break;
      case 'report':query('support','Preparing support report',report);break;
      case 'trace':
        if(!s.root) {info('Access required',txt('Allow the local service on Overview to use diagnostics.'));break;}
        if(s.trace.active) {
          confirm('Stop verbose logging?', 'Existing events stay in memory and will be included in support reports. Clear them in Event history to leave them out.', 'Stop logging',()=>change('verboseOff'));break;
        }
        confirm('Start verbose logging?', 'Record event names and elapsed times in RAM for up to 15 minutes or 16 KiB. This replaces the previous session. Reports include retained events even after logging stops.', 'Start logging',()=>change('verboseOn'));break;
      case 'events':
        if(!s.root){info('Access required',txt('Allow the local service on Overview to view diagnostic events.'));break;}
        query('verboseShow','Event history',data=>{s.trace=data;render();traceEvents(data);});break;
      case 'erase':
        confirm('Clear event history?', 'Stop logging and delete the events from memory. New reports will omit them.', 'Clear history',()=>change('verboseClear'),true);break;
      case 'privacy':
        info('Privacy and storage',txt('The app saves an installation receipt, startup permissions and the HDMI audio setting on the TV. It does not continuously log to flash.')+
          txt('Support reports include versions, system checks, file fingerprints and events in RAM, even with logging off. Clear Event history to omit those events. Nothing is sent automatically.'));break;
      case 'credits':
        info('Software credits',txt('DTS Passthrough  ·  '+version+'  ·  @mihir-io')+
          pair('Driver port','@josippapez / dts_restore_plus  ·  GPL v2')+
          pair('eARC routing','@rorygallagher2024 / glasshouse')+
          pair('HDMI input','@dakenf / lg-g5-dts')+
          pair('App reference','@Mokto / tvlauncher')+
          pair('webOS tools','@webosbrew / Homebrew Channel and native toolchain')+
          pair('Typography','@rsms / Inter  ·  SIL Open Font License')+
          pair('QR codes','@kazuhikoarase / qrcode-generator  ·  MIT')+
          pair('DTS logo','@simple-icons / Simple Icons  ·  DTS is a trademark of its owner.')+
          note('The matching audio module source is available with this release.'),{cls:'wide credits'});break;
    }
  }
  function back() {
    if(modal.firstChild){if(closeAction) closeAction();return;}
    if(!key()?.startsWith('nav-')) {focus('nav-'+s.tab);return;}
    if(s.tab!=='overview'){showTab('overview',true);return;}
    act('close');
  }
  function move(direction) {
    const id=key(),vertical=direction==='up'||direction==='down';
    const delta=direction==='down'||direction==='right'?1:-1;
    if(modal.firstChild) {
      const list=buttons(modal);
      if(list.length) focus(list[(list.indexOf(document.activeElement)+delta+list.length)%list.length].dataset.key);
      return;
    }
    if(id==='close') { if(direction==='down')focus(null);else if(direction==='left')focus('nav-'+s.tab);return; }
    const isNav=id?.startsWith('nav-');
    if(!vertical) {
      if(isNav && direction==='right') showTab(id.slice(4));
      if(!isNav && direction==='left') focus('nav-'+s.tab);
      else if(!isNav && direction==='right') {
        if(['powerOn','firstStream'].includes(id)) return;
        act(id);
      }
      return;
    }
    const list=buttons(app.querySelector(isNav?'nav':'main'));
    const next=list.indexOf(document.activeElement)+delta;
    if(next<0) focus('close');
    else if(next<list.length) {
      const target=list[next].dataset.key;
      if(isNav) showTab(target.slice(4),true); else focus(target);
    }
  }
  document.addEventListener('keydown',e=>{
    const k=({37:'left',38:'up',39:'right',40:'down',461:'back',8:'back',27:'back',13:'ok',32:'ok',9:e.shiftKey?'up':'down'})[e.keyCode];
    if(!k) return;
    e.preventDefault();
    if((k==='ok'||k==='back')&&e.repeat) return;
    if(k==='ok') { if(key()) act(key()); }
    else if(k==='back')back();
    else move(k);
  });
  document.addEventListener('mousemove',e=>{
    const b=e.target.closest('button');
    if(b&&(!modal.firstChild||modal.contains(b))&&b!==document.activeElement) b.focus({preventScroll:true});
  });
  document.addEventListener('click',e=>{
    const b=e.target.closest('button');
    if(!b||modal.firstChild&&!modal.contains(b))return;
    b.focus({preventScroll:true});
    act(b.dataset.key);
  });
  function polling() {
    clearTimeout(refreshTimer);
    if(document.hidden)return;
    refreshTimer=setTimeout(async()=>{
      if(!document.hidden && (active()||s.tab==='diagnostics'||s.page==='pending')) await refresh();
      polling();
    },7000);
  }
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden && !modal.firstChild) refresh(true);
    polling();
  });
  window.addEventListener('resize',resize);
  resize();render();refresh();polling();
})();
