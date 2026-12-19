'use strict';
// Keep TV preferences separate from the audio installation receipt. Each
// action maps to an empty, named request. The Rust controller owns all writes.
function soundChecklist({dialog,button,icon,badge,txt,escape,working,focus,dismiss,request,human}) {
  const rows=[
    ['soundOutput','Sound Out','Choose HDMI (ARC) Device or Optical for your receiver/soundbar.',
      [['external_arc','HDMI (ARC) Device','outputHdmi'],['external_optical','Optical','outputOptical'],['tv_speaker','TV Speaker','outputSpeakers']]],
    ['soundOutputDigital','Digital Sound Output','Pass Through sends encoded audio to your receiver/soundbar.',
      [['passThrough','Pass Through','digitalPass'],['auto','Auto','digitalAuto'],['pcm','PCM','digitalPcm']]],
    ['eArcSupport','eARC Support','Turn on for DTS-HD Master Audio over HDMI eARC.',
      [['on','On','earcOn'],['off','Off','earcOff']]],
    ...[1,2,3,4].map(n=>['inputAudioFormatHDMI'+n,'HDMI '+n+' input format',
      'Choose Bitstream if this input sends DTS.',
      [['bitstream','Bitstream','hdmi'+n+'Bitstream'],['pcm','PCM','hdmi'+n+'Pcm']]])
  ];
  const key=i=>'sound-'+i;
  const returnInput=(data,i)=>i>=3&&data.returnPort===i-2;
  const optical=data=>data.settings.soundOutput==='external_optical';
  const hint=(data,i)=>returnInput(data,i)?'Audio return port. Changing this format can switch to TV Speaker.':
    i===2&&optical(data)?'Optical carries DTS core without eARC.':rows[i][2];
  const current=(row,data)=>row[3].find(([v])=>v===data.settings[row[0]]);
  const same=(a,b)=>rows.every(([k])=>a.settings[k]===b.settings[k]);
  const changed=(data,i)=>{
    if(i===2 && data.settings.soundOutput==='tv_speaker') {
      show(data,0,'The TV switched to TV Speaker. Check Sound Out before changing eARC again.');
    } else show(data,i,'Settings changed. Review the current values before trying again.');
  };
  const read=async()=>{
    const data=await request('soundRead');
    if(!data.settings) throw Error('settings read failed');
    return data;
  };
  async function review(i=0,action) {
    const applying=!!action;
    working(applying?'Updating sound setting':'Reading TV settings',applying?'Checking the current value':'Checking Sound Out and HDMI inputs');
    let attempted=false;
    try {
      let state=await read(),message='';
      if(applying) {
        if(!same(action.before,state)) return changed(state,i);
        else if(document.hidden) message='Return to the app to change a setting.';
        else {
          working('Updating sound setting','Waiting for the TV to confirm');
          attempted=true;
          const result=await request(action.choice[2]);
          state=await read();
          if(!result.verified || current(rows[i],state)!==action.choice)
            throw Error('sound setting unconfirmed');
          message=rows[i][1]+' is set to '+action.choice[1]+'.';
          if(i!==0&&action.before.settings.soundOutput==='external_arc'&&state.settings.soundOutput==='tv_speaker')
            message='The TV switched to TV Speaker. Select Sound Out to reconnect your receiver/soundbar.';
        }
      }
      show(state,i,message);
    } catch(e) {
      // The native preflight declined before writing. Only reread here.
      // A post-write error still needs explicit verification by the user.
      if(attempted && e.message==='sound settings changed' && !document.hidden) {
        try {return changed(await read(),i);} catch(_) { /* offer a manual refresh */ }
      }
      dialog(attempted?'Change unconfirmed':'Couldn’t read settings',
        txt(human(e.message))+txt(attempted?'Refresh to check the saved value. The app won’t repeat the change.':'You can also check Sound in TV Settings.'),
        [['Close',dismiss],['Refresh',()=>review(i)]]);
    }
  }
  function choose(data,i) {
    const row=rows[i], value=current(row,data);
    const cancel=()=>show(data,i);
    if(!value) {
      dialog(row[1],txt('This setting is unavailable or has a value this version does not recognize. Check it in the TV’s Sound menu.'),
        [['Back',cancel]],{back:cancel});return;
    }
    const changes=row[3].filter(x=>x!==value);
    const buttons=changes.map(option=>[option[1],()=>review(i,{before:data,choice:option}),'primary']);
    const help=i===0?'Changing Sound Out can switch speakers. Lower the volume first.':
      i===2&&value[0]==='on'&&data.settings.soundOutput==='external_arc'?'Turning off eARC may switch Sound Out to TV Speaker. Lower the volume first.':
      i<3?'This may interrupt audio or change which formats your player can send.':
      returnInput(data,i)?'If this happens, select HDMI (ARC) Device again in Sound Out.':
      'Playback may pause while the player reconnects.';
    dialog(row[1],txt('Current setting  ·  '+value[1])+txt(hint(data,i)+' '+help)+
      txt('The TV keeps this preference after you remove the app.'),
      [['Cancel',cancel],...buttons],{back:cancel,cls:'wide'});
  }
  function show(data,i,message='') {
    const port=Number.isInteger(data.returnPort)&&data.returnPort>=1&&data.returnPort<=4?data.returnPort:null;
    const hdmi=data.settings.soundOutput==='external_arc',selected=hdmi||optical(data);
    const connected=hdmi&&(data.link==='eARC'||data.link==='ARC');
    const status=connected?data.link+' connected'+(port?'  ·  HDMI '+port:''):
      hdmi?'HDMI (ARC) Device selected':optical(data)?'Optical selected':
      data.settings.soundOutput==='tv_speaker'?'No passthrough output selected':'Sound Out unavailable';
    let body='<div class="receiver">'+badge(status,selected?'port':'alert',selected?'good':'warm')+'</div>'+
      txt(message||'Check marks show recommended settings. Select a row to change it.')+'<div class="rows">';
    for(const [index,row] of rows.entries()) {
      const value=current(row,data),optional=index===2&&optical(data);
      const ok=index===0?selected:!optional&&value===row[3][0];
      const detail=hint(data,index);
      body+=button(key(index),'row setting '+(ok?'matched':''),
        (ok?icon('check'):optional?'<span class="optional" aria-hidden="true">–</span>':value?'<span class="emptyCheck"></span>':icon('alert'))+
        '<span class="text"><span class="label">'+row[1]+'</span><span class="note">'+detail+'</span></span>'+
        '<span class="value">'+escape(value?value[1]:'Unavailable')+'</span>'+icon('right'),
        'aria-label="'+escape(row[1]+', '+(value?value[1]:'Unavailable')+(ok?', recommended':optional?', optional for Optical':''))+'"');
    }
    dialog('TV sound checklist',body+'</div>',[['Refresh',()=>review(i)],['Done',dismiss]],
      {cls:'wide checklist',rows:rows.map((_,index)=>[key(index),()=>choose(data,index)])});
    focus(key(i));
  }
  return ()=>review();
}
