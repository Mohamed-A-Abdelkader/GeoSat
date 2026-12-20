const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync('ui/app.js','utf8');
assert(src.includes('Show all scenes intersecting the selected area'));
assert(src.includes('allIntersecting:hyperionAllIntersecting'));
assert(src.includes('hyperionResultPage*pageSize'));
assert(!src.includes('Diagnostic report created. Upload it here'));
assert(src.includes("button.onclick=downloadHyperionDiagnostic"));
assert(src.includes('Prefix exported spectral band names (N/A)'));
assert(src.includes('Additional ancillary files (N/A)'));
const code=src.slice(src.indexOf('function drawHyperFootprints('),src.indexOf('function updateHyperSelection('));
const drawn=[];
const ctx={step:3,hyperionDownloadPage:false,dataType:'hyperspectral',hyperSensor:'hyperion',hyperionAllIntersecting:true,hyperionFootRenderer:null,hyperionFocusedId:null,
 rows:[{id:'x',foot:{a:1}},{id:'y',foot:{a:2}},{id:'z',foot:null}],ids:['x'],
 outlines:{clearLayers(){drawn.length=0}},L:{geoJSON(foot,options){return {addTo(){drawn.push({foot,options})}}}}};
vm.createContext(ctx);vm.runInContext(code+'\ndrawHyperFootprints();',ctx);
assert.equal(drawn.length,2);assert.notEqual(drawn[0].options.style.color,drawn[1].options.style.color);
ctx.hyperionAllIntersecting=false;vm.runInContext('drawHyperFootprints()',ctx);assert.equal(drawn.length,1);
ctx.dataType='hyperspectral';ctx.hyperSensor='emit';ctx.hyperionAllIntersecting=true;vm.runInContext('drawHyperFootprints()',ctx);assert.equal(drawn.length,1);
console.log('PASS: all-intersection option, report export without toast, scene preview paging, all-footprint rendering, EMIT selected-only map behavior.');
