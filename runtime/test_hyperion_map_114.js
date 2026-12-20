'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'ui/app.js'),'utf8');
const poly=(w,s,e,n)=>({type:'Polygon',coordinates:[[[w,s],[e,s],[e,n],[w,n],[w,s]]]});
const product={id:'VERIFY-L1T',processingLevel:'L1T',spectral:true,pendingVerification:true,publicScenePlan:true};
const rows=Array.from({length:631},(_,i)=>({id:'scene'+i,displayId:'scene'+i,date:'2005-09-15',locationVerified:true,dateVerified:true,selectable:true,foot:poly(33.6+(i%30)*.008,24.15+Math.floor(i/30)*.013,33.604+(i%30)*.008,24.16+Math.floor(i/30)*.013),coverage:.35,cloud:0,score:20,options:[product],candidateOptions:[product]}));
rows[0].foot=poly(30.6,25.2,30.9,27.8);rows[1].foot=poly(31.3,25.2,31.6,27.8);
rows[105].foot=poly(31.45,25.8,31.75,28.0);rows[219].foot=poly(32.5,25.2,32.8,27.8);
const elements={},layers=[],buttons=[],cards=[],checks=[],feet=[];
let popup=null,fit=0,scroll=0,canvasOptions=null,persist=0,rendererRemoved=0;
function element(id){
 const classes=new Set();
 return {id,innerHTML:'',textContent:'',value:'',children:[],checked:false,dataset:{},classList:{add(x){classes.add(x)},toggle(x,on){if(on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},appendChild(x){this.children.push(x)},scrollIntoView(){scroll++},querySelectorAll(){return[]}};
}
const $=id=>{
 if(id.startsWith('hyperionScene')&&/\d+$/.test(id))return cards.find(c=>c.id===id)||null;
 return elements[id]||(elements[id]=element(id));
};
const card=$('card');let html='';
const ctx={console,rows,ids:['scene1'],hyperionFocusedId:null,hyperionResultPage:0,hyperionFootRenderer:null,hyperionAllIntersecting:true,step:3,dataType:'hyperspectral',hyperSensor:'hyperion',hyperionDownloadPage:false,hyperionMetadataOnly:false,searchDiagnostics:{},hyperionLevelPreference:'auto',hyperionProductChoices:Object.fromEntries(rows.map(r=>[r.id,product.id])),hyperionSearchMessage:'',ar:false,busy:false,
  $,T:(a,b)=>ctx.ar?a:b,esc:x=>String(x??''),head:(a,b)=>a+b,tip:x=>x,hyperspectralBandInfo:()=>'',persistWizard(){persist++},document:{createElement:tag=>element(tag)},
  map:{fitBounds(){fit++},closePopup(){popup=null},hasLayer(){return true},removeLayer(){rendererRemoved++}},
  outlines:{clearLayers(){layers.length=0}},L:{canvas(o){canvasOptions=o;return{o}},geoJSON(foot,options={}){const l={foot,options,events:{},addTo(){layers.push(this);return this},on(n,fn){this.events[n]=fn;return this},bindTooltip(){return this},getBounds(){return{}}};return l},popup(){return {setLatLng(){return this},setContent(n){popup=n;return this},openOn(){return this}}}},
};
Object.defineProperty(card,'innerHTML',{get(){return html},set(value){html=value;cards.length=checks.length=feet.length=0;for(const m of value.matchAll(/data-hyperion-card="(\d+)"/g)){const i=+m[1],c=element('hyperionScene'+i),ch=element('checkbox'),f=element('button');c.dataset.hyperionCard=i;ch.dataset.hyperionScene=i;f.dataset.hyperionFoot=i;ch.checked=ctx.ids.includes(rows[i].id);cards.push(c);checks.push(ch);feet.push(f)}}});
card.querySelectorAll=selector=>selector==='[data-hyperion-card]'?cards:selector==='[data-hyperion-scene]'?checks:selector==='[data-hyperion-foot]'?feet:[];
vm.createContext(ctx);
vm.runInContext(src.slice(src.indexOf('function hyperionReview(){'),src.indexOf('function hyperionDownloadProgressPage(){'))+src.slice(src.indexOf('function hyperionFootprintContains('),src.indexOf('function updateHyperSelection(')),ctx);
const run=x=>vm.runInContext(x,ctx);
const layer=i=>layers.find(l=>l.foot===rows[i].foot);
const color=i=>layer(i).options.style.color;
const change=(i,checked)=>{const ch=checks.find(c=>c.dataset.hyperionScene===i);assert.ok(ch);ch.checked=checked;ch.onchange()};
run('hyperionReview()');
assert.equal(layers.length,631);assert.equal(color(0),'#d28c38');assert.equal(color(1),'#0085ff');
assert.equal(canvasOptions.pane,'hyperionFootPane');assert.ok(canvasOptions.tolerance>=5);
assert.equal(layer(0).options.bubblingMouseEvents,false);assert.equal(layer(0).options.interactive,true);
layer(219).events.click({latlng:{lat:26.5,lng:32.65}});
assert.equal(ctx.hyperionResultPage,2);assert.equal(ctx.hyperionFocusedId,'scene219');assert.deepEqual(Array.from(ctx.ids),['scene1']);assert.ok(scroll>0);assert.equal(color(219),'#ff3030');
assert.equal(layers.at(-1).foot,rows[219].foot);assert.ok($('hyperionScene219').classList.contains('focused-hyperion-scene'));
change(219,true);assert.equal(color(219),'#0085ff');assert.equal(ctx.hyperionFocusedId,null);assert.equal(color(1),'#0085ff');
change(219,false);assert.equal(color(219),'#d28c38');assert.deepEqual(Array.from(ctx.ids),['scene1']);
feet.find(x=>x.dataset.hyperionFoot===219).onclick();assert.equal(color(219),'#ff3030');assert.equal(fit,1);
run('drawHyperFootprints()');assert.equal(color(219),'#ff3030');
run('hyperionReview()');assert.equal(color(219),'#ff3030');assert.ok($('hyperionScene219').classList.contains('focused-hyperion-scene'));
layer(105).events.click({latlng:{lat:26.7,lng:31.52}});
assert.equal(popup.children[1].children.length,2);
popup.children[1].children.find(b=>b.textContent.includes('scene105')).onclick();assert.equal(ctx.hyperionResultPage,1);assert.equal(color(105),'#ff3030');assert.equal(color(1),'#0085ff');
assert.deepEqual(Array.from(ctx.ids),['scene1']);
$('hyperionScene106').onclick({target:{closest(){return null}}});assert.equal(color(106),'#ff3030');assert.equal(color(105),'#d28c38');
change(105,true);change(106,true);assert.equal(color(105),'#0085ff');assert.equal(color(106),'#0085ff');assert.equal(color(1),'#0085ff');
$('hyperionClear').onclick();assert.equal(ctx.ids.length,0);assert.equal(ctx.hyperionFocusedId,null);assert.equal(color(106),'#d28c38');
run('chooseHyperionFootprint(null,{latlng:{lat:26.5,lng:30.75}})');assert.equal(ctx.hyperionResultPage,0);assert.equal(color(0),'#ff3030');
run('chooseHyperionFootprint(null,{latlng:{lat:1,lng:1}})');assert.equal(ctx.hyperionFocusedId,'scene0');
ctx.ar=true;run('hyperionReview()');assert.match(html,/محدد للتنزيل/);assert.equal(color(0),'#ff3030');
ctx.hyperionAllIntersecting=false;ctx.ids=['scene1'];run('drawHyperFootprints()');assert.equal(layers.length,2);assert.equal(color(0),'#ff3030');
ctx.hyperSensor='emit';run('drawHyperFootprints()');assert.equal(layers.length,1);assert.equal(color(1),'#1665a8');assert.equal(layer(1).options.pane,undefined);assert.equal(ctx.hyperionFootRenderer,null);assert.equal(rendererRemoved,1);
assert.match(src,/getPane\('hyperionFootPane'\)\.style\.zIndex=480/);
assert.match(src,/if\(step===3&&dataType==='hyperspectral'&&hyperSensor==='hyperion'&&!hyperionDownloadPage\)chooseHyperionFootprint\(null,e\)/);
assert.ok(persist>0);
console.log('PASS: 631-scene map fixture, event callbacks, page jumps, overlap picker, blue checkbox, gold deselection, persistent red focus, multiple selections, map fallback, dedicated pane and EMIT isolation.');
