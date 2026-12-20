'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const s=fs.readFileSync(require('path').join(__dirname,'ui/app.js'),'utf8');
const elements={};
const ctx={
 console,Math,Number,JSON,String,Array,Set,Map,Error,Intl,Date,clearTimeout,setTimeout,
 $:id=>elements[id]||(elements[id]={textContent:'',value:'',hidden:false,disabled:false,setAttribute(){},querySelectorAll(){return []}}),
 T:(a,b)=>ctx.ar?a:b,esc:x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
 ar:false,hyperionFootRenderer:null,hyperSensor:'emit',hyperionDownloadPage:false,coordinateFormat:'dms',boundaryFormat:'decimal',lastCoordinate:null,badgeTimer:null,region:null,hyperScanSerial:0,estimateSerial:0,
 map:{getCenter:()=>({lat:24.33,lng:33.41}),fitBounds:()=>{}},L:{geoJSON:()=>({addTo(){},getBounds(){return{}}})},outlines:{clearLayers(){}},step:3,dataType:'hyperspectral',emitDownloadPage:false,rows:[],ids:[],busy:false,hyperMetadataOnly:false,hyperCheckMode:'online',lineSpeed:20,settings:{saved:true},persistWizard(){},
 tip:s=>s,head:(a,b)=>a+' '+b,hyperspectralBandInfo:()=>'',api:async(op,p)=>({known:3,reachable:3,bytes:550000000,files:['RFL','RFLUNCERT','MASK'].map(type=>({type,status:'reachable',bytes:1}))})
};
vm.createContext(ctx);
vm.runInContext(s.slice(s.indexOf('function formatDMS('),s.indexOf('const drawing=')),ctx);
const run=code=>vm.runInContext(code,ctx);
assert.equal(run("parseDMS('34°12′10″ E','lon')"),34+12/60+10/3600);
assert.equal(run("parseDMS('25 30 00 S','lat')"),-25.5);
assert.equal(run("parseDMS('0 30 00 W','lon')"),-0.5);
assert.equal(run("parseDMS('-0 30 00','lon')"),-0.5);
for(const bad of ["'30 60 0 N','lat'","'91 0 0 N','lat'","'0 0 0 W','lat'","'-10 0 0 N','lat'","'10 0 60 E','lon'","'oops','lat'"])assert.throws(()=>run('parseDMS('+bad+')'));
for(const [v,axis] of [[33.410765,'lon'],[-24.334502,'lat'],[-179.99999999,'lon'],[0,'lat'],[89.99999999,'lat']]){
 ctx.v=v;ctx.axis=axis;assert(Math.abs(run('parseDMS(formatDMS(v,axis,5),axis)')-v)<2e-9);
}
assert.equal(run("formatDMS(12.999999999,'lon',1)"),'13° 00′ 00.0″ E');
ctx.region={type:'Polygon',coordinates:[[[33.41,24.33],[33.51,24.33],[33.51,24.43],[33.41,24.43],[33.41,24.33]]]};
run('updateMapStatus()');assert.match(elements.areaReadout.textContent,/^Area: \d+\.\d+ km²$/);assert.match(elements.coords.textContent,/°.*UTM 36N/);
ctx.coordinateFormat='decimal';run('updateMapStatus()');assert(!elements.coords.textContent.includes('°'));
ctx.ar=true;run('updateMapStatus()');assert(elements.areaReadout.textContent.startsWith('المساحة:'));ctx.ar=false;
const rect=(x,y,w,h)=>[[x,y],[x+w,y],[x+w,y+h],[x,y+h],[x,y]];
ctx.outer={type:'Polygon',coordinates:[rect(0,0,2,2)]};
ctx.hole={type:'Polygon',coordinates:[rect(0,0,2,2),rect(.5,.5,1,1)]};
assert(Math.abs(run('studyAreaKm2(hole)/studyAreaKm2(outer)')-.75)<.001);
ctx.region=null;run('updateMapStatus()');assert(elements.areaReadout.hidden);
vm.runInContext(s.slice(s.indexOf('function hyperReview(){'),s.indexOf('function emitDownloadProgressPage(){')),ctx);
ctx.rows=[
 {id:'a',date:'2026-01-01',auto:true,score:92,cover:87.5,cloud:null,missing:[],review:{score_weight:85,files:[{type:'RFL',derived:false},{type:'MASK',derived:true},{type:'RFLUNCERT',derived:false}]}},
 {id:'b',date:'2026-01-02',auto:false,score:null,cover:null,cloud:null,missing:['RFLUNCERT','MASK'],review:{files:[{type:'RFL',derived:false}]}}
];ctx.ids=['a'];
(async()=>{
 run('hyperReview()');
 assert(elements.card.innerHTML.includes('87.5%'));
 assert(elements.card.innerHTML.includes('N/A'));
 assert(elements.card.innerHTML.includes('92/100'));
 assert(elements.card.innerHTML.includes('Suggested'));
 assert(elements.card.innerHTML.includes('RFLUNCERT'));
 assert(elements.next.disabled===false);
 elements.emitClear.onclick();assert(elements.next.disabled===true);
 elements.emitSuggested.onclick();assert(elements.next.disabled===false);
 await run('checkHyperLinks()');
 assert(elements.hyperEst0.innerHTML.includes('550.0 MB'));
 assert(elements.hyperEst0.innerHTML.includes('Reachable links 3/3'));
 assert(elements.hyperSelection.textContent.includes('550.0 MB'));
 ctx.ar=true;run('hyperReview()');assert(elements.card.innerHTML.includes('التغطية'));assert(!elements.card.innerHTML.includes('285 bands'));
 ctx.settings.saved=false;run('hyperReview()');assert(elements.hyperEst0.textContent.includes('NASA'));
 console.log('PASS: DMS parsing, round trip, seconds carry, negative coordinates, invalid input, area-only summary, hole area, Arabic/English output, EMIT card generation, selection, online/unauthenticated estimates');
})().catch(e=>{console.error(e);process.exitCode=1})
