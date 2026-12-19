'use strict';
// Keep TV preferences separate from the audio installation receipt. Each
// action maps to an empty, named request. The Rust controller owns all writes.
function soundChecklist({dialog,button,icon,badge,txt,escape,working,focus,dismiss,request,human}) {
  const rows=[
    ['soundOutput','Sound Out','Choose HDMI (ARC) Device to use the receiver.',
      [['external_arc','HDMI (ARC) Device','outputHdmi'],['external_optical','Optical','outputOptical'],['tv_speaker','TV Speaker','outputSpeakers']]],
    ['soundOutputDigital','Digital Sound Output','Pass Through sends the encoded signal to the receiver.',
      [['passThrough','Pass Through','digitalPass'],['auto','Auto','digitalAuto'],['pcm','PCM','digitalPcm']]],
    ['eArcSupport','eARC Support','Turn on for automatic startup and DTS-HD Master Audio.',
      [['on','On','earcOn'],['off','Off','earcOff']]],
    ...[1,2,3,4].map(n=>['inputAudioFormatHDMI'+n,'HDMI '+n+' input format',
      'Choose Bitstream if this input sends DTS.',
      [['bitstream','Bitstream','hdmi'+n+'Bitstream'],['pcm','PCM','hdmi'+n+'Pcm']]])
  ];
  const key=i=>'sound-'+i;
  const current=(row,data)=>row[3].find(([v])=>v===data.settings[row[0]]);
  const same=(a,b)=>rows.every(([k])=>a.settings[k]===b.settings[k]);
  const read=async()=>{
    const data=await request('soundRead');
    if(!data.settings) throw Error('settings read failed');
    return data;
  };
  async function review(i=0,action) {
    const applying=!!action;
    working(applying?'Updating sound setting':'Reading TV settings',applying?'Checking the current value':'Checking the receiver and HDMI inputs');
    let attempted=false;
    try {
      let state=await read(),message='';
      if(applying) {
        if(!same(action.before,state)) message='Settings changed. Review the current values before trying again.';
        else if(document.hidden) message='Return to the app to change a setting.';
        else {
          working('Updating sound setting','Waiting for the TV to confirm');
          attempted=true;
          const result=await request(action.choice[2]);
          state=await read();
          if(!result.verified || current(rows[i],state)!==action.choice)
            throw Error('sound setting unconfirmed');
          message=rows[i][1]+' is set to '+action.choice[1]+'.';
        }
      }
      show(state,i,message);
    } catch(e) {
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
      i<3?'This may interrupt audio or change which formats your player can send.':
      'Only this input will change. Playback may pause while the player reconnects.';
    dialog(row[1],txt('Current setting  ·  '+value[1])+txt(row[2]+' '+help)+
      txt('The TV keeps this preference after you remove the app.'),
      [['Cancel',cancel],...buttons],{back:cancel,cls:'wide'});
  }
  function show(data,i,message='') {
    const port=Number.isInteger(data.returnPort)&&data.returnPort>=1&&data.returnPort<=4?data.returnPort:null;
    const connected=data.link==='eARC'||data.link==='ARC';
    const status=connected?data.link+' connected'+(port?'  ·  HDMI '+port:''):'HDMI return unconfirmed';
    let body='<div class="receiver">'+badge(status,connected?'port':'alert',data.link==='eARC'?'good':'warm')+'</div>'+
      txt(message||'Check marks show recommended settings. Select a row to change it.')+'<div class="rows">';
    for(const [index,row] of rows.entries()) {
      const value=current(row,data),ok=value===row[3][0];
      const detail=index>=3&&port===index-2?'Audio return port. This format only applies when used as an input.':row[2];
      body+=button(key(index),'row setting '+(ok?'matched':''),
        (ok?icon('check'):value?'<span class="emptyCheck"></span>':icon('alert'))+
        '<span class="text"><span class="label">'+row[1]+'</span><span class="note">'+detail+'</span></span>'+
        '<span class="value">'+escape(value?value[1]:'Unavailable')+'</span>'+icon('right'),
        'aria-label="'+escape(row[1]+', '+(value?value[1]:'Unavailable')+(ok?', recommended':''))+'"');
    }
    dialog('TV sound checklist',body+'</div>',[['Refresh',()=>review(i)],['Done',dismiss]],
      {cls:'wide checklist',rows:rows.map((_,index)=>[key(index),()=>choose(data,index)])});
    focus(key(i));
  }
  return ()=>review();
}
