const {chromium}=require('playwright');
const path=require('node:path');
const fs=require('node:fs');
const mock=require('./fixture.cjs');
(async()=>{
  const b=await chromium.launch();
  try {
    const dir=path.resolve('build/screens');
    fs.mkdirSync(dir,{recursive:true});
    for(const [name,setup] of Object.entries({overview:{},formats:{},credits:{},permission:{root:false},active:{mode:'power-on',state:'loaded'},startup:{},report:{trace:{active:false,status:'stopped',events:[{elapsed_ms:0,event:'recording_started'},{elapsed_ms:1087,event:'listening'}]}},manage:{mode:'first-stream',state:'waiting'},diagnostics:{},confirm:{},blocked:{blocked:true},checklist:{},optical:{settings:{soundOutput:'external_optical'}},speaker:{settings:{soundOutput:'tv_speaker'}},preference:{settings:{soundOutputDigital:'auto'}}})) {
      const page=await b.newPage({viewport:{width:1920,height:1080}});
      page.on('pageerror',e=>console.error('error',e));
      page.on('console',msg=>{if(msg.type()==='error')console.log(msg.text())});
      await page.addInitScript(mock,setup);
      await page.goto('file://'+path.resolve(fs.readFileSync('build/test-app-path','utf8').trim(),'index.html'));
      await page.waitForSelector('.hero .pill',{timeout:4500});
      if(['startup','manage','diagnostics','report'].includes(name))
        await page.click('[data-key=nav-'+(name==='report'?'diagnostics':name)+']');
      if(name==='report'){await page.click('[data-key=report]');await page.waitForSelector('[data-key=option2]');}
      if(['checklist','preference','optical','speaker'].includes(name)){
        await page.click('[data-key=nav-diagnostics]');
        await page.click('[data-key=soundChecklist]');
        await page.waitForSelector('[data-key=sound-0]');
        if(name==='preference')await page.click('[data-key=sound-1]');
      }
      if(name==='formats')await page.click('[data-key=formats]');
      if(name==='credits'){await page.click('[data-key=nav-about]');await page.click('[data-key=credits]');}
      if(name==='confirm')await page.keyboard.press('Enter');
      await page.evaluate(()=>document.fonts.ready);
      await page.waitForTimeout(180);
      await page.screenshot({path:path.join(dir,name+'.png')});
      console.log(name,await page.locator('h1').textContent(),await page.evaluate(()=>document.activeElement.dataset.key));
      await page.close();
    }
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
