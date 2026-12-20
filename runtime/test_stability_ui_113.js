const assert=require('assert'),fs=require('fs'),vm=require('vm'),path=require('path');
const src=fs.readFileSync(path.join(__dirname,'ui','app.js'),'utf8');
assert(src.includes('All available products'));assert(src.includes('Verify every raster block (slower)'));
const part=src.slice(src.indexOf('function hyperionFootprintContains('),src.indexOf('function drawHyperFootprints('));
let reviewed=0,scrolled=0,focus=null;
const ctx={step:3,dataType:'hyperspectral',hyperSensor:'hyperion',hyperionDownloadPage:false,hyperionResultPage:0,hyperionFocusedId:null,rows:Array.from({length:230},(_,i)=>({id:'id'+i})),ids:['id2'],
 hyperionReview(){reviewed++},persistWizard(){},$:()=>({classList:{add(){}},scrollIntoView(){scrolled++}}),drawHyperFootprints(r){focus=r}};
vm.createContext(ctx);vm.runInContext(part+'\nfocusHyperionResult("id219");',ctx);
assert.equal(ctx.hyperionResultPage,2);assert.equal(reviewed,1);assert.equal(scrolled,1);assert.equal(focus.id,'id219');assert.deepEqual(ctx.ids,['id2']);
const code='hyperionFootprintContains({type:"Polygon",coordinates:[[[0,0],[10,0],[10,10],[0,10],[0,0]],[[4,4],[6,4],[6,6],[4,6],[4,4]]]},';
assert.equal(vm.runInContext(code+'1,1)',ctx),true);assert.equal(vm.runInContext(code+'5,5)',ctx),false);assert.equal(vm.runInContext(code+'11,11)',ctx),false);
console.log('PASS: click-to-result page navigation without selection change, overlap geometry/hole test, all-level and optional verification controls.');
