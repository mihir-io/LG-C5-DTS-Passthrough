// Render the custom sound mark and static interference pattern once at build time.
const {Resvg}=require('@resvg/resvg-js');
const fs=require('node:fs');
const out='build/ui/';
function png(file,svg,width) {
  const res=new Resvg(svg,{fitTo:{mode:'width',value:width}});
  fs.writeFileSync(out+file,res.render().asPng());
}
function mark(card) {
 const edge=card?14:0, s=80+edge*2;
 const bars=[17,40,66,30,52,24,12];
 return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+s+' '+s+'">'+
 (card?'<rect width="108" height="108" rx="23" fill="#1d1b23"/>':'')+
 '<defs><linearGradient id="m" x1="0" x2="1" y1="0" y2="0"><stop stop-color="#ffbc7c"/><stop offset=".52" stop-color="#ff765b"/><stop offset="1" stop-color="#fa4f92"/></linearGradient></defs>'+
 '<g transform="translate('+edge+' '+edge+')"><path d="'+bars.map((h,i)=>'M'+(5+i*11.65)+' '+(40-h/2)+'v'+h).join('')+'" stroke-linecap="round" stroke-width="7.8" fill="none" stroke="url(#m)"/></g></svg>';
}
png('mark.png',mark(false),160);
png('icon.png',mark(true),80);
png('large.png',mark(true),130);
let ribbons='';
const gauss=(x,m,w)=>Math.exp(-Math.pow((x-m)/w,2));
for(let k=0;k<3;k++){
 const count=[56,53,24][k];
 for(let i=0;i<count;i++){
  const t=i/(count-1);
  let d='';
  for(let x=-20;x<=1020;x+=3){
   let y=0;
   if(k===0) y=235 + 17*Math.sin(x*.012+t*3) - (112+57*t)*gauss(x,595+186*t,102+55*t)
     + (98+25*t)*gauss(x,800+163*t,132) + (15+25*t)*gauss(x,409-40*t,75);
   if(k===1) y=224 + 34*Math.sin(x*.012+t*3.8) + (70+75*t)*gauss(x,564+143*t,111)
     - (144+18*t)*gauss(x,900+130*t,125) - 27*gauss(x,386-40*t,70);
   if(k===2) y=238 + 70*Math.sin(x*.008+t*1.56) - 74*gauss(x,722-95*t,140)+65*gauss(x,880,155);
   d+=(x===-20?'M':'L')+x+','+y.toFixed(2);
  }
  const a=(k===2?.12:.28)+.6*Math.pow(1-t,4)+.27*Math.pow(t,3);
  ribbons+='<path d="'+d+'" stroke="url(#w'+k+')" opacity="'+a.toFixed(3)+'" stroke-width="'+(k===2?.82:1.45)+'"/>';
 }
}
const colors=[
 ['#87276d','#ff6183','#ffba78','#ff6452','#f3629f'],
 ['#734fa8','#c866bc','#fb4277','#d34496','#ffa462'],
 ['#8755a0','#ed527b','#fe9bb3','#ac7afb','#ea769e']];
const shades=colors.map((list,i)=>'<linearGradient id="w'+i+'" x1="0" x2="1" y1="0" y2="0">'+list.map((c,j)=>'<stop offset="'+j/4+'" stop-color="'+c+'"/>').join('')+'</linearGradient>').join('');
png('ribbons.png','<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 440"><defs>'+shades+'</defs><g fill="none">'+ribbons+'</g></svg>',1650);
