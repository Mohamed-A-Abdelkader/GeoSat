
'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const src=fs.readFileSync(path.join(__dirname,'ui/app.js'),'utf8');
const a=src.indexOf('function defaultStartForSelection(){');
const b=src.indexOf('function restoreWizard(){',a);
assert(a>=0&&b>a,'date default functions must exist');
const ctx={
 dataType:'multispectral',hyperSensor:'emit',
 q:{sensor:'s2',provider:'aws',product:'l2a',ls:'any',start:'',end:''},
 hyperionStart:'',hyperionEnd:'',emitStart:'',emitEnd:'',
 dateRangeCustomized:false,dateDefaultsVersion:0,
 iso:d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`,
};
vm.createContext(ctx);vm.runInContext(src.slice(a,b),ctx);
function start(sensor,provider='aws',product='l2a',mission='any',type='multispectral',hyper='emit'){
 ctx.dataType=type;ctx.hyperSensor=hyper;ctx.q.sensor=sensor;ctx.q.provider=provider;ctx.q.product=product;ctx.q.ls=mission;
 return vm.runInContext('defaultStartForSelection()',ctx);
}
assert.equal(start('s2'),'2017-03-28');
assert.equal(start('s2','cdse','l1c'),'2015-07-04');
assert.equal(start('s2','hls','hls'),'2015-07-04');
assert.equal(start('s1'),'2014-10-03');
assert.equal(start('a','nasa','AST_L1T'),'2000-03-08');
assert.equal(start('l','usgs','mss','any'),'1972-07-25');
assert.equal(start('l','usgs','l1','5'),'1984-03-06');
assert.equal(start('l','usgs','l1','4'),'1982-08-22');
assert.equal(start('l','usgs','l1','7'),'1999-04-18');
assert.equal(start('l','usgs','l1','8'),'2013-03-08');
assert.equal(start('l','usgs','l1','9'),'2021-10-31');
assert.equal(start('l','hls','hls','any'),'2013-04-11');
assert.equal(start('x','x','x','any','hyperspectral','emit'),'2022-08-09');
assert.equal(start('x','x','x','any','hyperspectral','hyperion'),'2001-05-01');
ctx.dataType='hyperspectral';ctx.hyperSensor='emit';ctx.q={...ctx.q,sensor:'s2',provider:'aws',product:'l2a'};
vm.runInContext('applyDefaultDateRange()',ctx);
assert.equal(ctx.q.start,'2022-08-09');
assert.equal(ctx.q.end,ctx.iso(new Date()));
assert.equal(ctx.emitStart,'2022-08-09');
ctx.q.start='2000-01-01';ctx.q.end='2999-01-01';
vm.runInContext('clampCurrentDateRange()',ctx);
assert.equal(ctx.q.start,'2022-08-09');
assert.equal(ctx.q.end,ctx.iso(new Date()));
console.log('PASS: sensor-specific date starts, automatic Windows-local current end date, sensor switching and date clamping');
