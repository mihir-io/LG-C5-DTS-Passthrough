'use strict';
// The TV remote can enter an address without opening a second on-screen keyboard.
const Syslog = (() => {
  function valid(ip,port) {
    const bytes=ip.split('.');
    if(bytes.length!==4 || bytes.some(x=>!/^(0|[1-9][0-9]{0,2})$/.test(x)||+x>255))
      return 'Enter four numbers from 0 to 255, separated by dots.';
    const [a,b]=bytes.map(Number);
    if(!(a===10 || (a===172&&b>=16&&b<=31) || (a===192&&b===168) || a===127))
      return 'Use a private IPv4 address on your local network.';
    if(!/^[1-9][0-9]{0,4}$/.test(port)||+port>65535)
      return 'Enter a UDP port from 1 to 65535.';
    return '';
  }
  function read(data) {
    const {syslogEnabled:on,syslogEndpoint:address}=data;
    if(typeof on!=='boolean'||(address===null?on:
       typeof address!=='string'||address.split(':').length!==2||!!valid(...address.split(':'))))
      throw Error('syslog read failed');
    return {on,address};
  }
  function editor({address,on},{button,dialog,focus,key,save,back}) {
    const values=address ? address.split(':') : ['', '5514'];
    let field=0, replace=true;
    const actions=[];
    const item=(id,label,fn,cls='pad-key',attr='')=>{
      actions.push([id,fn]);
      return button(id,cls,label,attr);
    };
    const fieldId=i=>'sys-field-'+i;
    function paint(error='') {
      for(let i=0;i<2;i++){
        const node=document.querySelector('[data-key="'+fieldId(i)+'"]');
        node.classList.toggle('editing',i===field);
        node.querySelector('b').textContent=values[i]||'—';
      }
      const line=document.getElementById('sys-instruction');
      line.classList.toggle('invalid',!!error);
      line.textContent=error||'Select a field, then use the keypad or your remote’s number buttons.';
    }
    function select(i) {field=i;replace=true;paint();}
    function enter(d) {
      const old=values[field], base=replace?'':old;
      if(d==='clear') values[field]='';
      else if(d==='delete') values[field]=old.slice(0,-1);
      else {
        if(d==='.' && field===1) return;
        if(d==='.' && (!base||base.endsWith('.')||base.split('.').length>3)) return;
        if(base.length>=(field===0?15:5)) return;
        values[field]=base+d;
      }
      replace=false;paint();
    }
    function submit() {
      const error=valid(...values);
      if(error){paint(error);return;}
      save(values.join(':'));
    }
    const left=['IPv4 address','UDP port'].map((name,i)=>item(fieldId(i),
      '<span>'+name+'</span><b></b>',()=>select(i),'sys-field')).join('')+
      item('sys-clear','Clear field',()=>enter('clear'),'pad-clear');
    const grid=['1','2','3','4','5','6','7','8','9','.','0','delete'];
    const pad=grid.map((d,i)=>item('sys-digit-'+i,d==='delete'?'<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M9 5h13v14H9l-7-7zM12 9l6 6m0-6-6 6"/></svg>':d,()=>enter(d),'pad-key',
      d==='delete'?'aria-label="Delete last digit"':d==='.'?'aria-label="Dot"':'')).join('');
    dialog('Syslog destination',
      '<div class="sys-entry"><div>'+left+'</div><div class="sys-pad">'+pad+'</div></div>'+
      '<p id="sys-instruction" aria-live="polite"></p>',
      [['Cancel',back],[on?'Save and switch':'Save',submit,'primary']],
      {cls:'sys-editor',rows:actions,back});
    paint();focus(fieldId(0));
    return {
      type(e){
        const d=e.key;
        if(/^[0-9.]$/.test(d)||d==='Decimal'||d==='Backspace'||d==='Delete'){
          e.preventDefault();
          if(key()?.startsWith('sys-field-') && key()!==fieldId(field)) select(Number(key().slice(-1)));
          enter(d==='Backspace'||d==='Delete'?'delete':d==='Decimal'?'.':d);
          return true;
        }
        return false;
      },
      move(direction){
        const id=key(), up=direction==='up',down=direction==='down',right=direction==='right';
        if(id?.startsWith('sys-digit-')){
          const n=Number(id.split('-').pop());
          if(down && n>=9) return focus('option1');
          if(up && n<3) return;
          if(!up && !down && !right && n%3===0) return focus(fieldId(field));
          if(right && n%3===2) return;
          return focus('sys-digit-'+(n+(up?-3:down?3:right?1:-1)));
        }
        if(id==='option0'||id==='option1'){
          if(up) return focus(id==='option0'?'sys-clear':'sys-digit-10');
          if(!down) focus(right?'option1':'option0');
          return;
        }
        const column=[fieldId(0),fieldId(1),'sys-clear','option0'], index=column.indexOf(id);
        if(right) return focus('sys-digit-'+[0,6,9][index]);
        const next=up?index-1:down?index+1:index;
        if(next!==index && next>=0){
          if(next<2)select(next);
          focus(column[next]);
        }
      }
    };
  }
  return {read,editor};
})();
