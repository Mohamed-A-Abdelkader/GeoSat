'use strict';
const assert=require('node:assert/strict'),http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const ui=path.resolve(process.argv[2]||path.join(__dirname,'ui'));
const polygon=(w,s,e,n)=>({type:'Polygon',coordinates:[[[w,s],[e,s],[e,n],[w,n],[w,s]]]});
const product={id:'VERIFY-L1T',processingLevel:'L1T',spectral:true,available:false,pendingVerification:true,publicScenePlan:true};
const rows=Array.from({length:631},(_,i)=>({id:'EO1H-test-'+i,displayId:'EO1H-test-'+i,date:'2005-09-15',hyper:true,hyperion:true,selectable:true,locationVerified:true,dateVerified:true,foot:polygon(33.6+(i%30)*.008,24.15+Math.floor(i/30)*.013,33.604+(i%30)*.008,24.16+Math.floor(i/30)*.013),coverage:.35,cloud:0,score:20,options:[product],candidateOptions:[product]}));
rows[0].foot=polygon(30.6,25.2,30.9,27.8);
rows[1].foot=polygon(31.3,25.2,31.6,27.8);
rows[105].foot=polygon(31.45,25.8,31.75,28.0);
rows[219].foot=polygon(32.5,25.2,32.8,27.8);
const ids=['EO1H-test-1'];
const state={dataType:'hyperspectral',hyperSensor:'hyperion',region:polygon(30,24,34,29),step:3,searchCompleted:true,hyperionAllIntersecting:true,hyperionLevelPreference:'auto',rows,ids,hyperionProductChoices:Object.fromEntries(rows.map(r=>[r.id,product.id])),dateDefaultsVersion:2,dateRangeCustomized:true};
let lang='en';
const server=http.createServer((req,res)=>{
 if(req.method==='POST'){res.setHeader('Content-Type','application/json');res.end(JSON.stringify(req.url==='/settings'?{lang,dark:false,path:'C:/test'}:{}));return}
 const f=path.join(ui,req.url.split('?')[0].replace(/^\//,'')||'index.html');
 if(!f.startsWith(ui)||!fs.existsSync(f)||!fs.statSync(f).isFile()){res.writeHead(404);res.end();return}
 res.setHeader('Content-Type',({'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml','.json':'application/json'})[path.extname(f)]||'application/octet-stream');res.end(fs.readFileSync(f));
});
(async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const url='http://127.0.0.1:'+server.address().port;
 const browser=await chromium.launch({executablePath:process.env.GEOSAT_CHROME_PATH||chromium.executablePath(),headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 try{
 const page=await browser.newPage({viewport:{width:1600,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>route.request().url().startsWith(url)?route.continue():route.fulfill({status:200,contentType:route.request().resourceType()==='image'?'image/svg+xml':'application/json',body:route.request().resourceType()==='image'?'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#e7e0c5"/></svg>':'{"elements":[]}'}));
 await page.addInitScript(s=>sessionStorage.setItem('geosat.wizard.v3',JSON.stringify(s)),state);
 await page.goto(url+'/index.html#fixture');
 await page.waitForSelector('#hyperionScene0');
 await page.waitForFunction(()=>outlines.getLayers().length===631);
 await page.evaluate(()=>void map.setView([26.5,32],7,{animate:false}));
 await page.waitForTimeout(300);
 const style=idx=>page.evaluate(i=>{
  const bounds=JSON.stringify(rows[i].foot);
  const g=outlines.getLayers().find(l=>l.getLayers().some(p=>JSON.stringify(p.feature.geometry)===bounds));if(!g)return null;
  const p=g.getLayers()[0];return {color:p.options.color,weight:p.options.weight,pane:p.options.pane,interactive:p.options.interactive}
 },idx);
 const current=()=>page.evaluate(()=>({ids:[...ids],focus:hyperionFocusedId,page:hyperionResultPage}));
 const click=async(lat,lng)=>{
  const p=await page.evaluate(([lat,lng])=>{const p=map.latLngToContainerPoint([lat,lng]),r=map.getContainer().getBoundingClientRect();return {x:p.x+r.left,y:p.y+r.top}},[lat,lng]);
  await page.mouse.click(p.x,p.y);
 };
 assert.equal((await style(0)).color,'#d28c38');assert.equal((await style(1)).color,'#0085ff');
 assert.equal((await style(0)).pane,'hyperionFootPane');
 assert.ok(await page.evaluate(()=>+map.getPane('hyperionFootPane').style.zIndex>+map.getPane('placesPane').style.zIndex));
 await click(26.5,32.65);
 await page.waitForSelector('#hyperionScene219.focused-hyperion-scene');
 assert.deepEqual(await current(),{ids,focus:'EO1H-test-219',page:2});assert.equal((await style(219)).color,'#ff3030');
 assert.equal(await page.locator('[data-hyperion-scene="219"]').isChecked(),false);
 await page.locator('[data-hyperion-scene="219"]').check();
 assert.equal((await style(219)).color,'#0085ff');assert.equal((await current()).focus,null);
 await page.locator('[data-hyperion-scene="219"]').uncheck();
 assert.equal((await style(219)).color,'#d28c38');
 await page.locator('[data-hyperion-foot="219"]').click();assert.equal((await style(219)).color,'#ff3030');
 await page.evaluate(()=>{map.panBy([10,12],{animate:false});map.setZoom(map.getZoom()+1,{animate:false})});
 assert.equal((await style(219)).color,'#ff3030');
 await page.evaluate(()=>void map.setView([26.5,32],7,{animate:false}));await page.waitForTimeout(250);
 await click(26.7,31.52);
 await page.waitForSelector('.hyperion-overlap-list');
 assert.equal(await page.locator('.hyperion-overlap-list button').count(),2);
 await page.locator('.hyperion-overlap-list button').filter({hasText:'EO1H-test-105'}).click();
 await page.waitForSelector('#hyperionScene105.focused-hyperion-scene');
 assert.deepEqual(await current(),{ids,focus:'EO1H-test-105',page:1});
 assert.equal((await style(1)).color,'#0085ff');
 // Press card (not checkbox/button) changes focus without altering selection.
 await page.locator('#hyperionScene106 .hyper-id').click();
 assert.equal((await current()).focus,'EO1H-test-106');
 assert.equal((await style(106)).color,'#ff3030');
 // Multiple selections and clearing.
 await page.locator('[data-hyperion-scene="105"]').check();
 await page.locator('[data-hyperion-scene="106"]').check();
 assert.equal((await style(105)).color,'#0085ff');assert.equal((await style(106)).color,'#0085ff');assert.equal((await style(1)).color,'#0085ff');
 await page.locator('#hyperionClear').click();assert.equal((await current()).ids.length,0);assert.equal((await style(105)).color,'#d28c38');
 // Map scene clicks still navigate when reference layers are enabled.
 await page.evaluate(()=>{roadsOverlay.addTo(map);placesOverlay.addTo(map);map.setView([26.5,32],7,{animate:false});});await page.waitForTimeout(250);
 await click(26.5,30.75);await page.waitForSelector('#hyperionScene0.focused-hyperion-scene');
 assert.equal((await style(0)).color,'#ff3030');assert.equal((await current()).ids.length,0);
 // Direct map event fallback must hit polygon even if no canvas path callback.
 await page.evaluate(()=>void map.fire('click',{latlng:L.latLng(26.5,32.65)}));
 await page.waitForSelector('#hyperionScene219.focused-hyperion-scene');
 // Arabic re-render retains active footprint and color.
 await page.evaluate(()=>{ar=true;render()});assert.equal((await style(219)).color,'#ff3030');
 assert.match(await page.locator('.hyperion-map-legend').innerText(),/محدد للتنزيل/);
 // EMIT branch still only paints selected rows and its original styling.
 await page.evaluate(()=>{hyperSensor='emit';ids=['EO1H-test-1'];drawHyperFootprints()});
 assert.equal(await page.evaluate(()=>outlines.getLayers().length),1);assert.equal((await style(1)).color,'#1665a8');assert.notEqual((await style(1)).pane,'hyperionFootPane');
 assert.deepEqual(errors,[]);
 console.log('PASS: real Chromium + bundled Leaflet; 631 footprints; actual click, page navigation, overlaps, checkbox colors, card/footprint focus, pan/zoom, reference layers, Arabic redraw, map fallback and EMIT isolation.');
 }finally{await browser.close();server.close()}
})().catch(e=>{console.error(e);server.close();process.exitCode=1});
