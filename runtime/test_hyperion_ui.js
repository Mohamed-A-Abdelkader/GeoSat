'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync(require('path').join(__dirname,'ui/app.js'),'utf8');
const elements={};
const ctx={
 console,Math,Number,JSON,String,Array,Set,Map,Error,Intl,Date,clearTimeout,setTimeout,
 $:id=>elements[id]||(elements[id]={textContent:'',innerHTML:'',value:'',hidden:false,disabled:false,querySelectorAll(){return []},setAttribute(){}}),
 T:(a,b)=>ctx.ar?a:b,esc:x=>String(x??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
 hyperionResultPage:0,hyperionFocusedId:null,searchDiagnostics:{},ar:false,hyperSensor:'hyperion',hyperionLevelPreference:'auto',hyperionProductChoices:{scene1:'l1t'},hyperionSearchMessage:'',hyperionMetadataOnly:false,
 step:3,dataType:'hyperspectral',rows:[],ids:['scene1'],settings:{},busy:false,lineSpeed:20,
 tip:s=>'<aside>'+s+'</aside>',head:(a,b)=>a+' '+b,hyperspectralBandInfo:()=>'<section>198 calibrated channels</section>',
 updateHyperionSelection(){},persistWizard(){},drawHyperFootprints(){},map:{fitBounds(){}},L:{geoJSON:()=>({getBounds(){return{}}})},
};
vm.createContext(ctx);
const start=src.indexOf('function hyperionReview(){');
const end=src.indexOf('function hyperionDownloadProgressPage(){',start);
vm.runInContext(src.slice(start,end),ctx);
ctx.rows=[
 {id:'scene1',entityId:'scene1',date:'2006-05-03',score:94,coverage:87.5,cover:87.5,cloud:null,auto:true,suggested:true,downloadable:true,foot:{type:'Polygon',coordinates:[]},options:[
  {id:'l1t',processingLevel:'L1T',productName:'EO-1 Hyperion Level 1T Product Bundle',available:true,spectral:true,sizeBytes:2048,catalogBandCount:242,availableBandCount:242,calibratedAvailableBandCount:198,expectedCalibratedBandCount:198},
  {id:'l1r',processingLevel:'L1R',productName:'EO-1 Hyperion Level 1R Product',available:true,spectral:true,sizeBytes:1024,catalogBandCount:242,availableBandCount:242,calibratedAvailableBandCount:198,expectedCalibratedBandCount:198}],availableOptions:[{id:'l1t',processingLevel:'L1T',productName:'EO-1 Hyperion Level 1T Product Bundle',available:true,spectral:true,sizeBytes:2048,catalogBandCount:242,availableBandCount:242,calibratedAvailableBandCount:198,expectedCalibratedBandCount:198}]},
 {id:'scene2',entityId:'scene2',date:'2007-02-10',score:null,coverage:null,cover:null,cloud:null,auto:false,suggested:false,downloadable:false,foot:null,options:[],availableOptions:[]}
];
ctx.hyperionProductChoices={scene1:'l1t'};
vm.runInContext('hyperionReview()',ctx);
assert(elements.card.innerHTML.includes('EO-1 Hyperion Level 1T Product Bundle'));
assert(elements.card.innerHTML.includes('87.50%'));
assert(elements.card.innerHTML.includes('Suggested'));
assert(elements.card.innerHTML.includes('No downloadable band files available'));
assert(elements.hyperionSelection.textContent.includes('Band sets with availability checked: 1'));
const oldRows=ctx.rows,oldChoices=ctx.hyperionProductChoices;
const pending={id:'L1GST',processingLevel:'L1GST',spectral:true,available:false,pendingVerification:true,calibratedCatalogBandCount:198,catalogBandCount:242,bandItems:[{bandNumber:8}]};
ctx.rows=[{id:'scene1',date:'2001-07-13',score:null,coverage:null,cloud:null,locationVerified:false,dateVerified:true,selectable:true,downloadable:false,options:[pending],candidateOptions:[pending],availableOptions:[]}];
ctx.hyperionProductChoices={scene1:'L1GST'};ctx.ids=['scene1'];
vm.runInContext('hyperionReview()',ctx);
assert(elements.card.innerHTML.includes('198/198 calibrated in catalog'));
assert(elements.card.innerHTML.includes('AOI overlap is unverified'));
assert(elements.card.innerHTML.includes('Download availability: not checked yet.'));
assert(elements.hyperionSelection.textContent.includes('Band sets pending verification: 1'));
assert.equal(elements.next.disabled,false);
ctx.rows=oldRows;ctx.hyperionProductChoices=oldChoices;
ctx.ar=true;vm.runInContext('hyperionReview()',ctx);
assert(elements.card.innerHTML.includes('التغطية'));
assert(elements.card.innerHTML.includes('مرشّح'));
assert(src.includes('hyperionQualityScreening'));
assert(src.includes('hyperionQualityLevel'));
assert(src.includes('spectralTypePrefix'));
assert(src.includes('One shared Earthdata token for ASTER, HLS and EMIT'));
assert(src.includes('Connected · Download permission granted'));
assert(src.includes('USGS ERS username (shared)'));
assert(src.includes('USGS M2M Application Token — Hyperion'));
assert(src.includes('Add spectral type (VNIR / SWIR)'));
console.log('PASS: Hyperion scene cards, actual USGS product options, availability, coverage, recommendation, selected product, Arabic/English localization');
console.log('PASS: Hyperion band naming and quality controls, consolidated NASA Earthdata card, and permission-aware USGS connection status');
(async()=>{
 const searchStart=src.indexOf('function showHyperionSearchProgress(status){');
 const searchEnd=src.indexOf('function hyperionReview(){',searchStart);
 const searchCtx={
  ...ctx,ar:false,dataType:'hyperspectral',hyperSensor:'hyperion',region:{type:'Polygon',coordinates:[]},
  q:{start:'2001-05-01',end:'2017-03-13',limit:25},hyperionLevelPreference:'auto',
  hyperionAllIntersecting:false,hyperionProductChoices:{},hyperionSearchMessage:'',hyperionDownloadPage:false,rows:[],ids:[],count:0,
  searchCompleted:false,step:2,busy:false,apiCalls:[],hyperionSearchUiSerial:0,hyperionSearchRunning:false,lastHyperionSearchFingerprint:'',searchDiagnostics:{},
  api:async(op,args)=>{searchCtx.apiCalls.push({op,args});if(op==='hyperionSearchStart')return {searchId:'test-id',fingerprint:'test-fingerprint'};if(op==='hyperionSearchStatus')return {searchId:'test-id',status:'complete',result:{downloadPermission:true},rows:[{id:'EO1H1',entityId:'EO1H1',date:'2006-05-03',score:100,coverage:100,cloud:null,suggested:false,downloadable:false,selectable:true,locationVerified:true,dateVerified:true,options:[{id:'L1GST',processingLevel:'L1GST',productName:'Catalog bands',pendingVerification:true,spectral:true,calibratedCatalogBandCount:198}],candidateOptions:[{id:'L1GST',pendingVerification:true,spectral:true}],foot:null}]};throw Error(op);},
  persistWizard(){},render(){searchCtx.didRender=true},msg(v){searchCtx.message=v}
 };
 vm.createContext(searchCtx);
 vm.runInContext(src.slice(searchStart,searchEnd),searchCtx);
 await vm.runInContext('executeSearchAndOpenPreview()',searchCtx);
 assert.equal(searchCtx.apiCalls[0].op,'hyperionSearchStart');
 assert.equal(searchCtx.apiCalls[1].op,'hyperionSearchStatus');
 assert.equal(searchCtx.step,3);
 assert.equal(searchCtx.searchCompleted,true);
 assert.deepEqual(Array.from(searchCtx.ids),[]); // pending choices are not automatically recommended
 assert.equal(searchCtx.hyperionProductChoices.EO1H1,'L1GST');
 assert.equal(searchCtx.didRender,true);
 console.log('PASS: Async Hyperion search opens preview with pending catalog choice; no automatic recommendation');
})().catch(e=>{console.error(e);process.exit(1)});
