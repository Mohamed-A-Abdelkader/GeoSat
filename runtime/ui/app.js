'use strict'
const $=id=>document.getElementById(id),key=location.hash.slice(1),esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
let hyperionResultPage=0,hyperionFootRenderer=null,hyperionFocusedId=null;
let searchDiagnostics=null,dataType='multispectral',hyperSensor='emit',hyperProduct='emit_l2a',hyperMetadataOnly=false,hyperAux=false,hyperPrefix=true,emitDownloadPage=false,hyperionDownloadPage=false,hyperionMetadataOnly=false,hyperionAllIntersecting=false,hyperionLevelPreference='auto',hyperionProductChoices={},hyperionSearchMessage='',hyperionQualityScreening=false,hyperionQualityLevel='basic',hyperionQualityFilenameStatus=false,hyperionQualityReport=true,searchCompleted=false,preflightMode='headers',probeLimit=24,lineSpeed=20,estimateSerial=0,qualityLevel='disabled',alternatives=10,strict=false,replaceScenes=false,ar=true,step=1,settings,region,mode='',points=[],rows=[],ids=[],merge=false,busy=false,count=0,job=null
const T=(a,b)=>ar?a:b, msg=s=>$('msg').textContent=s

function hyperspectralBandInfo(){
 if(hyperSensor==='hyperion')return '<section class="band-info-card"><h3>'+T('الباندات الطيفية المتوقعة','Expected spectral bands')+'</h3><div class="band-stat-grid"><div><b>242</b><span>'+T('قناة في منتج L1','L1 product bands')+'</span></div><div><b>198</b><span>'+T('قناة معايرة','Calibrated channels')+'</span></div><div><b>196</b><span>'+T('قناة معايرة فريدة بعد التداخل','Unique calibrated channels after overlap')+'</span></div><div><b>30 m</b><span>'+T('الدقة المكانية','Spatial resolution')+'</span></div></div><p>'+T('يجمع المستشعر 220 قناة طيفية فريدة.','The instrument collects 220 unique spectral channels.')+'</p><p><b>VNIR:</b> B008–B057 · 50 channels · 426.82–925.41 nm</p><p><b>SWIR:</b> B077–B224 · 148 channels · 912.45–2395.50 nm</p><p>'+T('النطاق الطيفي الاسمي 357–2576 nm، وعرض العينة الطيفية يقارب 10 nm. القنوات B001–B007 وB058–B076 وB225–B242 غير معايرة ولا تُعامل كقنوات صالحة للتحليل.','Nominal instrument range is 357–2576 nm with approximately 10 nm sampling. B001–B007, B058–B076 and B225–B242 are uncalibrated and must not be treated as valid analysis channels.')+'</p><p>'+T('يتم جلب مستويات L1R وL1Gst وL1T المتاحة لكل مشهد من خيارات USGS الفعلية؛ لا يُفترض توفر كل مستوى لكل مشهد.','Available L1R, L1Gst and L1T products are discovered per scene from live USGS download options; no level is assumed to exist for every scene.')+'</p></section>';
 if(hyperProduct!=='emit_l2a')return '';
 return '<section class="band-info-card"><h3>'+T('الباندات الطيفية المتوقعة','Expected spectral bands')+'</h3>'+
 '<div class="band-stat-grid"><div><b>285</b><span>'+T('قناة انعكاس طيفي','Spectral reflectance channels')+'</span></div><div><b>381–2493 nm</b><span>'+T('نطاق الأطوال الموجية','Wavelength range')+'</span></div><div><b>~7.5 nm</b><span>'+T('الدقة الطيفية التقريبية','Approx. spectral resolution')+'</span></div><div><b>60 m</b><span>'+T('الدقة المكانية','Spatial resolution')+'</span></div></div>'+
 '<p><b>'+T('الانعكاس الطيفي:','Reflectance:')+'</b> reflectance_0 – reflectance_284</p>'+
 '<p><b>'+T('ملفات المنتج','Product files')+':</b> EMIT_L2A_RFL · EMIT_L2A_RFLUNCERT · EMIT_L2A_MASK</p>'+
 '<p>'+T('ملف الانعكاس يحتوي 285 قناة؛ ملف عدم اليقين يقدم تقديرًا لكل بكسل ولكل قناة. ملف القناع يتضمن 6 أعلام ثنائية وطبقتي بيانات (AOD وH₂O). مراكز الأطوال الموجية الدقيقة تُقرأ من بيانات كل مشهد ولا تُفترض كقيم ثابتة.','The reflectance file contains 285 channels; the uncertainty file provides per-pixel, per-channel uncertainty. The mask file contains 6 binary flags and 2 data layers (AOD and H₂O). Exact wavelength centers are read from each granule metadata, not assumed as fixed values.')+'</p></section>';
}
let warnTimer=null;
function showWarn(message,ms=9000){
 const el=$('warn');if(!el)return;
 el.innerHTML='<span class="warn-text"></span><button type="button" id="closeWarn" aria-label="'+T('إغلاق','Close')+'">×</button>';
 el.querySelector('.warn-text').textContent=message;el.hidden=false;
 const close=()=>{el.hidden=true;if(warnTimer)clearTimeout(warnTimer);warnTimer=null};
 el.querySelector('#closeWarn').onclick=close;
 if(warnTimer)clearTimeout(warnTimer);
 warnTimer=setTimeout(close,ms);
}
function clearWarn(){const el=$('warn');if(el)el.hidden=true;if(warnTimer)clearTimeout(warnTimer);warnTimer=null}

const today=new Date(),iso=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`,todayISO=iso(today);
let dateDefaultsVersion=0,dateRangeCustomized=false,wizardRestored=false,hyperionSearchRunning=false,lastHyperionSearchFingerprint=null,hyperionSearchUiSerial=0;
let q={limit:50,ls:'any',prefix:true,spectralTypePrefix:true,aux:false,provider:'aws',sensor:'s2',product:'l2a',mode:'groups',groups:['vnir','swir'],cloud:10,start:iso(new Date(+today-90*86400000)),end:iso(today)}
const WIZARD_KEY='geosat.wizard.v3';
let boundaryFormat='decimal',coordinateFormat='dms',hyperCheckMode='online';
let hyperionStart='2001-05-01',hyperionEnd='2017-03-13',emitStart=q.start,emitEnd=q.end;
let lastCoordinate=null,badgeTimer=null,hyperScanSerial=0;
function persistWizard(){
 try{
  const safeRows=(rows||[]).map(({raw,...r})=>r);
  sessionStorage.setItem(WIZARD_KEY,JSON.stringify({q,region,dataType,hyperSensor,hyperProduct,hyperMetadataOnly,hyperAux,hyperPrefix,emitDownloadPage,hyperionDownloadPage,hyperionMetadataOnly,hyperionAllIntersecting,hyperionLevelPreference,hyperionProductChoices,hyperionSearchMessage,hyperionQualityScreening,hyperionQualityLevel,hyperionQualityFilenameStatus,hyperionQualityReport,hyperionStart,hyperionEnd,emitStart,emitEnd,searchCompleted,searchDiagnostics,step,ids,rows:safeRows,count,merge,strict,qualityLevel,replaceScenes,alternatives,preflightMode,probeLimit,lineSpeed,boundaryFormat,coordinateFormat,hyperCheckMode,dateDefaultsVersion,dateRangeCustomized}));
 }catch(e){}
}

function defaultStartForSelection(){
 const missionStart={'1':'1972-07-25','2':'1975-01-22','3':'1978-03-05',
  '4':'1982-08-22','5':'1984-03-06','7':'1999-04-18','8':'2013-03-08','9':'2021-10-31'};
 const mssStart={'1':'1972-07-25','2':'1975-01-22','3':'1978-03-05',
  '4':'1982-07-25','5':'1984-03-06'};
 if(dataType==='hyperspectral')return hyperSensor==='hyperion'?'2001-05-01':'2022-08-09';
 if(q.sensor==='s1')return '2014-10-03';
 if(q.sensor==='s2'){
  if(q.provider==='hls')return '2015-07-04';
  return (q.product==='l1c'||q.product==='l1')?'2015-07-04':'2017-03-28';
 }
 if(q.sensor==='a')return '2000-03-08';
 if(q.sensor==='l'){
  if(q.provider==='hls')return '2013-04-11';
  if(q.product==='mss')return q.ls==='any'?'1972-07-25':(mssStart[q.ls]||'1972-07-25');
  if(q.ls==='any')return '1972-07-25';
  return missionStart[q.ls]||'1982-08-22';
 }
 return '1972-07-25';
}
function defaultEndForSelection(){
 const todayEnd=iso(new Date());
 if(dataType==='hyperspectral')return hyperSensor==='hyperion'?'2017-03-13':todayEnd;
 if(q.sensor==='a'){
  // Combined ASTER products that include SWIR are limited to the last nominal
  // acquisition day before the SWIR detector anomaly. TIR-only product has its
  // own later valid interval.
  if(['AST_09T','AST_05'].includes(q.product))return '2026-01-15';
  return '2008-04-22';
 }
 if(q.sensor==='l'){
  if(q.product==='mss'){
   const endByMission={'1':'1978-01-06','2':'1982-02-25','3':'1983-03-31','4':'1993-12-14','5':'2013-01-06'};
   return q.ls==='any'?'2013-01-06':(endByMission[q.ls]||'2013-01-06');
  }
  const endByMission={'4':'1993-12-14','5':'2013-01-06','7':'2024-01-19'};
  if(['4','5','7'].includes(String(q.ls)))return endByMission[q.ls];
 }
 return todayEnd;
}
function applyDefaultDateRange(){
 const start=defaultStartForSelection(),end=defaultEndForSelection();
 q.start=start;q.end=end;
 if(dataType==='hyperspectral'){
  if(hyperSensor==='hyperion'){hyperionStart=start;hyperionEnd=end}
  else{emitStart=start;emitEnd=end}
 }
 dateRangeCustomized=false;dateDefaultsVersion=2;
}
function clampCurrentDateRange(){
 const min=defaultStartForSelection(),max=defaultEndForSelection();
 if(!q.start||q.start<min)q.start=min;
 if(!q.end||q.end>max)q.end=max;
 if(q.start>q.end)q.end=max;
 if(dataType==='hyperspectral'){
  if(hyperSensor==='hyperion'){hyperionStart=q.start;hyperionEnd=q.end}
  else{emitStart=q.start;emitEnd=q.end}
 }
}
const MONTHS={jan:1,feb:2,mar:3,apr:4,may:5,jun:6,jul:7,aug:8,sep:9,oct:10,nov:11,dec:12};
function parseDateInput(value){
 const v=String(value||'').trim().replace(/[٠-٩]/g,ch=>String('٠١٢٣٤٥٦٧٨٩'.indexOf(ch))).replace(/[۰-۹]/g,ch=>String('۰۱۲۳۴۵۶۷۸۹'.indexOf(ch)));if(!v)return null;
 let y,m,d,match;
 if((match=v.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/))){y=+match[1];m=+match[2];d=+match[3]}
 else if((match=v.match(/^(\d{1,2})[-/ ]([A-Za-z]{3,9})[-/ ,]+(\d{4})$/))){d=+match[1];m=MONTHS[match[2].slice(0,3).toLowerCase()];y=+match[3]}
 else if((match=v.match(/^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$/))){d=+match[1];m=+match[2];y=+match[3]}
 else return null;
 const dt=new Date(Date.UTC(y,m-1,d));
 if(!Number.isFinite(dt.getTime())||dt.getUTCFullYear()!==y||dt.getUTCMonth()!==m-1||dt.getUTCDate()!==d)return null;
 return `${String(y).padStart(4,'0')}-${String(m).padStart(2,'0')}-${String(d).padStart(2,'0')}`;
}
function dateField(id,value,min,max){return '<div class="date-entry"><input type="text" inputmode="numeric" autocomplete="off" spellcheck="false" data-date-field="1" id="'+id+'" placeholder="YYYY-MM-DD" aria-label="'+T('التاريخ بصيغة سنة-شهر-يوم','Date as YYYY-MM-DD')+'" value="'+esc(value||'')+'" data-min-date="'+min+'" data-max-date="'+max+'"><button type="button" class="date-calendar" id="open'+id+'Picker" aria-haspopup="dialog" aria-expanded="false" aria-label="'+T('فتح التقويم','Open calendar')+'">▦</button></div>'}
let geoCalendar=null;
function closeGeoCalendar(){if(!geoCalendar)return;geoCalendar.remove();geoCalendar=null;for(const id of ['start','end']){$('open'+id+'Picker')?.setAttribute('aria-expanded','false')}}
function calendarPosition(rect,width,height,vw,vh){
 const left=Math.max(8,Math.min(vw-width-8,rect.left+(rect.width-width)/2));
 const below=rect.bottom+6,available=vh-below-8;
 if(available>=100||rect.top<100)return {left,top:Math.max(8,Math.min(below,vh-48)),availableHeight:Math.max(40,available)};
 return {left,top:Math.max(8,rect.top-6-Math.min(height,rect.top-14)),availableHeight:Math.max(40,rect.top-14)};
}
function openGeoCalendar(id){
 const anchor=$(id),trigger=$('open'+id+'Picker');if(!anchor||!trigger)return;
 const wasOpen=geoCalendar?.dataset.field===id;closeGeoCalendar();if(wasOpen)return;
 const min=anchor.dataset.minDate,max=anchor.dataset.maxDate,selected=parseDateInput(anchor.value)||q[id]||min;
 let view=new Date(selected+'T12:00:00Z'),year=view.getUTCFullYear(),month=view.getUTCMonth();
 const pad=n=>String(n).padStart(2,'0'),iso=(y,m,d)=>y+'-'+pad(m+1)+'-'+pad(d);
 const panel=document.createElement('div');panel.className='geo-calendar-popup';panel.dataset.field=id;
 panel.setAttribute('role','dialog');panel.setAttribute('aria-label',T('اختيار التاريخ','Choose date'));panel.dir='ltr';
 const language=ar?'ar-EG':'en-US';
 function place(){
  if(!anchor.isConnected){closeGeoCalendar();return}
  const rect=anchor.getBoundingClientRect(),position=calendarPosition(rect,panel.offsetWidth,panel.offsetHeight,window.innerWidth,window.innerHeight);
  panel.style.left=position.left+'px';panel.style.top=position.top+'px';panel.style.maxHeight=position.availableHeight+'px';
 }
 function draw(){
  const minY=Number(min.slice(0,4)),maxY=Number(max.slice(0,4));
  const months=Array.from({length:12},(_,i)=>new Intl.DateTimeFormat(language,{month:'short',timeZone:'UTC'}).format(new Date(Date.UTC(2000,i,1))));
  const years=Array.from({length:maxY-minY+1},(_,i)=>minY+i);
  const offset=new Date(Date.UTC(year,month,1)).getUTCDay(),days=new Date(Date.UTC(year,month+1,0)).getUTCDate();
  const prev=new Date(Date.UTC(year,month,0)),next=new Date(Date.UTC(year,month+1,1));
  panel.innerHTML='<div class="geo-calendar-head"><button type="button" data-nav="-1" aria-label="'+T('الشهر السابق','Previous month')+'" '+(iso(prev.getUTCFullYear(),prev.getUTCMonth(),prev.getUTCDate())<min?'disabled':'')+'>‹</button><select aria-label="'+T('الشهر','Month')+'" data-month>'+months.map((name,i)=>'<option value="'+i+'" '+(i===month?'selected':'')+'>'+esc(name)+'</option>').join('')+'</select><select aria-label="'+T('السنة','Year')+'" data-year>'+years.map(y=>'<option value="'+y+'" '+(y===year?'selected':'')+'>'+y+'</option>').join('')+'</select><button type="button" data-nav="1" aria-label="'+T('الشهر التالي','Next month')+'" '+(iso(next.getUTCFullYear(),next.getUTCMonth(),1)>max?'disabled':'')+'>›</button></div><div class="geo-calendar-grid">'+Array.from({length:7},(_,i)=>'<span>'+esc(new Intl.DateTimeFormat(language,{weekday:'short',timeZone:'UTC'}).format(new Date(Date.UTC(2024,0,7+i))))+'</span>').join('')+'<span></span>'.repeat(offset)+Array.from({length:days},(_,i)=>{const v=iso(year,month,i+1);return '<button type="button" data-day="'+v+'" '+(v<min||v>max?'disabled':'')+' class="'+(v===selected?'chosen':'')+'" aria-label="'+v+'">'+(i+1)+'</button>'}).join('')+'</div>';
  panel.querySelectorAll('[data-nav]').forEach(b=>b.onclick=()=>{const d=new Date(Date.UTC(year,month+Number(b.dataset.nav),1));year=d.getUTCFullYear();month=d.getUTCMonth();draw()});
  panel.querySelector('[data-month]').onchange=e=>{month=Number(e.target.value);draw()};
  panel.querySelector('[data-year]').onchange=e=>{year=Number(e.target.value);draw()};
  panel.querySelectorAll('[data-day]').forEach(b=>b.onclick=()=>{anchor.value=b.dataset.day;closeGeoCalendar();commitDateField(id)});
  place();
 }
 document.body.appendChild(panel);geoCalendar=panel;trigger.setAttribute('aria-expanded','true');draw();
 panel.addEventListener('keydown',e=>{if(e.key==='Escape'){closeGeoCalendar();trigger.focus()}});
}
function bindGeoCalendar(id){const b=$('open'+id+'Picker');if(b)b.onclick=()=>openGeoCalendar(id)}
if(typeof document!=='undefined')document.addEventListener('pointerdown',e=>{if(geoCalendar&&!geoCalendar.contains(e.target)&&!e.target.closest('.date-calendar'))closeGeoCalendar()});
if(typeof window!=='undefined')window.addEventListener('resize',closeGeoCalendar);
if(typeof document!=='undefined')document.addEventListener('scroll',e=>{if(geoCalendar&&!geoCalendar.contains(e.target))closeGeoCalendar()},true);
function bindHyperionQuality(){
 const screen=$('hyperionQualityScreening');if(!screen)return;
 const level=$('hyperionQualityLevel'),status=$('hyperionQualityFilenameStatus'),report=$('hyperionQualityReport');
 function sync(){level.disabled=status.disabled=report.disabled=!hyperionQualityScreening}
 screen.onchange=()=>{hyperionQualityScreening=screen.checked;sync();persistWizard()};
 level.onchange=()=>{hyperionQualityLevel=level.value;persistWizard()};
 status.onchange=()=>{hyperionQualityFilenameStatus=status.checked;persistWizard()};
 report.onchange=()=>{hyperionQualityReport=report.checked;persistWizard()};
 $('hyperionBandNumberPrefix').onchange=e=>{q.prefix=e.target.checked;persistWizard()};
 $('hyperionSpectralTypePrefix').onchange=e=>{q.spectralTypePrefix=e.target.checked;persistWizard()};
 sync();
}
function commitDateField(id){
 const el=$(id);if(!el)return;
 const parsed=parseDateInput(el.value);
 if(!parsed){msg(T('تاريخ غير صالح. اكتب التاريخ بصيغة YYYY-MM-DD أو DD-MMM-YYYY.','Invalid date. Enter YYYY-MM-DD or DD-MMM-YYYY.'));el.value=q[id]||'';return}
 const min=el.dataset.minDate||defaultStartForSelection(),max=el.dataset.maxDate||defaultEndForSelection();
 if(parsed<min||parsed>max){msg(T('التاريخ خارج فترة إتاحة بيانات هذا المستشعر.','Date is outside this sensor/product availability period.'));el.value=q[id]||'';return}
 q[id]=parsed;el.value=parsed;if($(id+'Picker'))$(id+'Picker').value=parsed;dateRangeCustomized=true;clampCurrentDateRange();resetSearch();persistWizard();second();
}
function restoreWizard(){
 try{
  const s=JSON.parse(sessionStorage.getItem(WIZARD_KEY)||'null');if(!s)return;wizardRestored=true;dateDefaultsVersion=Number(s.dateDefaultsVersion||0);dateRangeCustomized=!!s.dateRangeCustomized;
  if(s.q)q={...q,...s.q};if(s.region)region=s.region;
  dataType=s.dataType||dataType;hyperSensor=s.hyperSensor||hyperSensor;hyperProduct=s.hyperProduct||hyperProduct;hyperMetadataOnly=!!s.hyperMetadataOnly;hyperAux=!!s.hyperAux;hyperPrefix=s.hyperPrefix!==false;emitDownloadPage=!!s.emitDownloadPage;hyperionDownloadPage=!!s.hyperionDownloadPage;hyperionMetadataOnly=!!s.hyperionMetadataOnly;hyperionAllIntersecting=!!s.hyperionAllIntersecting;hyperionLevelPreference=s.hyperionLevelPreference||'auto';hyperionProductChoices=s.hyperionProductChoices||{};hyperionSearchMessage=s.hyperionSearchMessage||'';hyperionQualityScreening=!!s.hyperionQualityScreening;hyperionQualityLevel=s.hyperionQualityLevel||'basic';hyperionQualityFilenameStatus=!!s.hyperionQualityFilenameStatus;hyperionQualityReport=s.hyperionQualityReport!==false;hyperionStart=s.hyperionStart||hyperionStart;hyperionEnd=s.hyperionEnd||hyperionEnd;emitStart=s.emitStart||emitStart;emitEnd=s.emitEnd||emitEnd;
  searchCompleted=!!s.searchCompleted;searchDiagnostics=s.searchDiagnostics||null;step=Math.min(3,Math.max(1,+s.step||1));
  ids=Array.isArray(s.ids)?s.ids:[];rows=Array.isArray(s.rows)?s.rows:[];
  count=+s.count||rows.length;merge=!!s.merge;strict=!!s.strict;
  if(dataType==='hyperspectral'&&hyperSensor==='hyperion'&&rows.some(r=>r.hyperion&&(r.selectable===undefined||!r.locationVerified||!r.dateVerified))){rows=[];ids=[];hyperionProductChoices={};count=0;searchCompleted=false;hyperionDownloadPage=false;step=Math.min(step,2)}
  qualityLevel=s.qualityLevel||qualityLevel;replaceScenes=!!s.replaceScenes;
  alternatives=s.alternatives||alternatives;preflightMode=s.preflightMode||preflightMode;
  probeLimit=s.probeLimit||probeLimit;lineSpeed=s.lineSpeed||lineSpeed;
  boundaryFormat=s.boundaryFormat==='dms'?'dms':'decimal';coordinateFormat=s.coordinateFormat==='decimal'?'decimal':'dms';hyperCheckMode=s.hyperCheckMode==='catalog'?'catalog':'online';
 }catch(e){}
}
restoreWizard();
if(!wizardRestored){
 applyDefaultDateRange();
}else if(dateDefaultsVersion<2){
 // Migrate saved sessions to the mission-aware first/last-availability table.
 // Preserve dates only when the user explicitly edited them.
 if(!dateRangeCustomized)applyDefaultDateRange();
 else dateDefaultsVersion=2;
}
document.addEventListener('change',()=>persistWizard());
document.addEventListener('input',()=>persistWizard());

async function api(op,p={}){
 const r=await fetch('/'+op,{method:'POST',headers:{'X-GeoSat':key,'Content-Type':'application/json'},body:JSON.stringify(p)})
 let j={};try{j=await r.json()}catch(e){}
 if(!r.ok||j.error)throw Error(j.error||('HTTP '+r.status))
 return j
}
function fault(e){msg(({disk_space:T('مساحة التخزين غير كافية؛ حرّر مساحة ثم أعد المحاولة.','Insufficient free disk space; free space and retry.'),area:T('راجع حدود المنطقة واستخدم مضلعًا صالحًا.','Check the boundary and use a valid polygon.'),date:T('راجع تاريخ البداية والنهاية.','Check the date range.'),NASA:T('أضف رمز Earthdata من الإعدادات أولًا.','Add an Earthdata token in Settings first.'),cdse_auth:T('أعد إدخال بيانات حساب Copernicus من الإعدادات.','Enter Copernicus credentials in Settings again.'),usgs_auth:T('أعد إدخال بيانات حساب USGS من الإعدادات.','Enter USGS credentials in Settings again.'),usgs_m2m_auth:T('تعذر تسجيل الدخول إلى USGS M2M. أعد اختبار اسم المستخدم ورمز التطبيق من الإعدادات.','USGS M2M authentication failed. Test the username and application token again in Settings.'),usgs_m2m_download_permission:T('حساب USGS متصل، لكنه لا يملك صلاحية M2M Download. اطلب الصلاحية من ملف ERS ثم أعد الاختبار.','USGS is connected, but the account lacks M2M Download permission. Request it from the ERS profile, then test again.'),network:T('تعذّر الاتصال بالكتالوج. جرّب فترة أقصر أو أعد المحاولة.','Catalog unavailable. Shorten the date range or retry.')})[e.message]||T('تعذّر تنفيذ الطلب. راجع الاتصال أو أعد فتح البرنامج.','Request failed. Check connectivity or reopen GeoSat.'))}
const map=L.map('map',{zoomControl:false,attributionControl:true}).setView([26.5,33.6],7)
L.control.zoom({position:'bottomleft'}).addTo(map)
map.attributionControl.setPrefix(false)
let tiles=0,roadTiles=0,placeTiles=0
// Explicit panes keep transparent reference tiles above the satellite basemap.
map.createPane('imageryPane');map.getPane('imageryPane').style.zIndex=200
map.createPane('roadsPane');map.getPane('roadsPane').style.zIndex=450
map.createPane('placesPane');map.getPane('placesPane').style.zIndex=460
const streets=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© <a target="_blank" href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).on('tileload',()=>{tiles++;clearWarn()}).on('tileerror',()=>showWarn(T('خريطة الأساس غير متاحة. يمكنك إدخال الإحداثيات.','Base map unavailable. You can enter coordinates.')))
const aerial=L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,maxNativeZoom:17,updateWhenIdle:true,keepBuffer:3,pane:'imageryPane',attribution:'Imagery © Esri, Earthstar Geographics, GIS User Community'})
const roadsOverlay=L.tileLayer('https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,maxNativeZoom:18,updateWhenIdle:true,keepBuffer:3,pane:'roadsPane',opacity:.85,attribution:'Transportation © Esri, HERE, Garmin, OpenStreetMap contributors'}).on('tileerror',()=>showWarn(T('تعذر تحميل طبقة الطرق.','Road overlay could not be loaded.')))
const placesOverlay=L.tileLayer('https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,maxNativeZoom:18,updateWhenIdle:true,keepBuffer:3,pane:'placesPane',opacity:.9,attribution:'Places & boundaries © Esri, HERE, Garmin, OpenStreetMap contributors'}).on('tileerror',()=>showWarn(T('تعذر تحميل طبقة أسماء المدن والحدود.','City names and boundaries could not be loaded.')))
// OSM supplements Esri with local roads and place names for the current viewport only.
map.createPane('osmRoadPane');map.getPane('osmRoadPane').style.zIndex=455
map.createPane('osmPlacePane');map.getPane('osmPlacePane').style.zIndex=465
// Hyperion only: keep clickable outlines above the AOI, roads, labels and their SVG renderers.
map.createPane('hyperionFootPane');map.getPane('hyperionFootPane').style.zIndex=480
const osmRoads=L.layerGroup([], {pane:'osmRoadPane'}),osmPlaces=L.layerGroup([], {pane:'osmPlacePane'})
let osmTimer=null,osmAbort=null,osmCache=new Map(),osmLastKey='',osmLoading=false,osmSeq=0
function osmName(tags){
 const preferred=ar?['name:ar','official_name:ar','alt_name:ar','name']:['name:en','official_name:en','int_name','name:latin','name'];
 for(const k of preferred){if(tags[k]&&String(tags[k]).trim())return String(tags[k]).trim()}
 return tags.name||tags['name:ar']||tags['name:en']||tags['name:latin']||'';
}
function osmStyle(highway){
 const major=['motorway','motorway_link','trunk','trunk_link','primary','primary_link'].includes(highway);
 const middle=['secondary','secondary_link','tertiary','tertiary_link'].includes(highway);
 return {color:major?'#fff0b5':middle?'#ffffff':'#dcecf4',weight:major?3.8:middle?2.8:1.9,opacity:Math.max(.35,roadOpacityValue/100),lineCap:'round',lineJoin:'round'};
}
function drawOsm(data){
 osmRoads.clearLayers();osmPlaces.clearLayers();
 const z=map.getZoom(),seen=new Set();
 for(const el of (data.elements||[])){
  const tags=el.tags||{},name=osmName(tags);
  if(el.type==='way'&&el.geometry?.length>1&&tags.highway){
   const line=L.polyline(el.geometry.map(p=>[p.lat,p.lon]),{...osmStyle(tags.highway),pane:'osmRoadPane'}).addTo(osmRoads);
   const roadLabel=name||(tags.ref?String(tags.ref):'');
   if(roadLabel&&z>=14)line.bindTooltip(esc(roadLabel),{permanent:true,direction:'center',className:'osm-road-label',opacity:.96,sticky:true});
   else if(roadLabel&&z>=12)line.bindTooltip(esc(roadLabel),{sticky:true,className:'osm-road-label'});
  }
  const isPlace=['node','way','relation'].includes(el.type)&&!!tags.place;
  const isBoundary=['way','relation'].includes(el.type)&&tags.boundary==='administrative'&&!!name;
  if(isPlace||isBoundary){
   const lat=el.lat??el.center?.lat,lon=el.lon??el.center?.lon;
   if(Number.isFinite(lat)&&Number.isFinite(lon)&&name){
    const key=name.toLowerCase()+'|'+lat.toFixed(3)+'|'+lon.toFixed(3);
    if(seen.has(key))continue;seen.add(key);
    const importantPlace=['city','town','village','hamlet','suburb','borough','quarter','neighbourhood','locality','isolated_dwelling','farm'].includes(tags.place);
    const admin=tags.boundary==='administrative';
    const minZoom=admin?9:({city:8,town:9,village:11,hamlet:12,suburb:13,borough:13,quarter:14,neighbourhood:14,locality:12,isolated_dwelling:15,farm:15}[tags.place]||13);
    if(z>=minZoom){
     const marker=L.circleMarker([lat,lon],{radius:admin?2.8:importantPlace?3:2.2,color:'#fff',weight:1,fillColor:admin?'#725a35':'#173c48',fillOpacity:.94,pane:'osmPlacePane'}).addTo(osmPlaces);
     marker.bindTooltip(esc(name),{permanent:true,direction:'top',offset:[0,-4],className:'osm-place-label'});
    }
   }
  }
 }
}

let mapDataSource='online',localMapSeq=0;
function drawLocalFeatures(fc){
 osmRoads.clearLayers();osmPlaces.clearLayers();
 for(const f of (fc.features||[])){
  const p=f.properties||{},name=osmName(p),layer=f.geometry?.type?.includes('Line')?osmRoads:osmPlaces;
  if(!f.geometry)continue;
  if(p._kind==='road'&&f.geometry.type.includes('Line')){
   const style=osmStyle(p.highway||'residential');
   const l=L.geoJSON(f,{style:()=>({...style,pane:'osmRoadPane'})}).addTo(osmRoads);
   if(name&&map.getZoom()>=13)l.eachLayer(x=>x.bindTooltip(esc(name),{sticky:true,className:'osm-road-label'}));
  }else if(p._kind==='place'&&name){
   const l=L.geoJSON(f,{pointToLayer:(feature,latlng)=>L.circleMarker(latlng,{radius:3,color:'#fff',weight:1,fillColor:'#173c48',fillOpacity:.95,pane:'osmPlacePane'})}).addTo(osmPlaces);
   l.eachLayer(x=>x.bindTooltip(esc(name),{permanent:true,direction:'top',className:'osm-place-label'}));
  }
 }
}
async function loadLocalViewport(){
 const seq=++localMapSeq,b=map.getBounds(),sw=b.getSouthWest(),ne=b.getNorthEast();
 const result=await api('localMapFeatures',{bounds:[sw.lng,sw.lat,ne.lng,ne.lat],limit:5000}).catch(e=>({error:String(e)}));
 if(seq!==localMapSeq||mapDataSource!=='local')return;
 if(result.error){
  showWarn(result.error==='offline_not_ready'?T('لم يتم ربط قاعدة GeoPackage بعد. نزّل بيانات مصر أولًا ثم اختر القاعدة المحلية.','No local GeoPackage is connected. Download the Egypt data first, then select local mode.'):T('تعذر قراءة قاعدة GeoPackage المحلية: ','Could not read local GeoPackage: ')+result.error);
  osmRoads.clearLayers();osmPlaces.clearLayers();return;
 }
 clearWarn();drawLocalFeatures(result);
}
function setMapDataSource(source){
 mapDataSource=source;
 if(source==='local'){if(osmAbort)osmAbort.abort();loadLocalViewport()}
 else{osmLastKey='';loadOsmViewport()}
}
async function loadOsmViewport(){
 if(!map.hasLayer(osmRoads)&&!map.hasLayer(osmPlaces))return;
 if(mapDataSource==='local'){loadLocalViewport();return}
 const z=map.getZoom(),b=map.getBounds(),sw=b.getSouthWest(),ne=b.getNorthEast(),area=(ne.lat-sw.lat)*(ne.lng-sw.lng);
 if(z<10||area>2.5){osmRoads.clearLayers();osmPlaces.clearLayers();return}
 const box=[sw.lat,sw.lng,ne.lat,ne.lng].map(v=>v.toFixed(4)).join(','),bucket=z<13?12:z<15?14:16,key=box+'|'+bucket;
 if(key===osmLastKey&&osmCache.has(key))return;
 if(osmCache.has(key)){osmLastKey=key;drawOsm(osmCache.get(key));return}
 osmLastKey=key;if(osmAbort)osmAbort.abort();const seq=++osmSeq;osmLoading=true;
 const highways=z<13?'motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link':z<15?'motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|unclassified|residential|living_street':'motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|unclassified|residential|living_street|service|track|path|footway|cycleway|pedestrian|bridleway|steps';
 const q='[out:json][timeout:45];(way["highway"~"^('+highways+')$"]('+box+'););out geom;(node["place"~"^(city|town|village|hamlet|suburb|borough|quarter|neighbourhood|locality|isolated_dwelling|farm)$"]('+box+');way["place"~"^(city|town|village|hamlet|suburb|borough|quarter|neighbourhood|locality|isolated_dwelling|farm)$"]('+box+');relation["place"~"^(city|town|village|hamlet|suburb|borough|quarter|neighbourhood|locality|isolated_dwelling|farm)$"]('+box+');way["boundary"="administrative"]["name"]('+box+');relation["boundary"="administrative"]["name"]('+box+'););out center tags;';
 // Public Overpass instances can be busy. Use POST and sequential failover; never fire parallel requests.
 const endpoints=['https://overpass.private.coffee/api/interpreter','https://overpass-api.de/api/interpreter','https://maps.mail.ru/osm/tools/overpass/api/interpreter'];
 let lastErr=null,success=false;
 for(const endpoint of endpoints){
  if(seq!==osmSeq)break;
  const controller=new AbortController();osmAbort=controller;let timedOut=false;
  const timer=setTimeout(()=>{timedOut=true;controller.abort()},50000);
  try{
   const body='data='+encodeURIComponent(q);
   const r=await fetch(endpoint,{method:'POST',headers:{'Accept':'application/json','Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'},body,signal:controller.signal,cache:'no-store'});
   if(!r.ok)throw Error('HTTP '+r.status);
   const text=await r.text();
   if(!text||!text.trim().startsWith('{'))throw Error('Invalid Overpass response');
   const data=JSON.parse(text);
   if(seq!==osmSeq)return;
   if(!Array.isArray(data.elements))throw Error('Incomplete Overpass response');
   osmCache.set(key,data);while(osmCache.size>24)osmCache.delete(osmCache.keys().next().value);
   drawOsm(data);lastErr=null;success=true;break;
  }catch(e){
   lastErr=e;
   if(seq!==osmSeq)break;
   // A viewport change cancels the request; a timeout/network failure proceeds to the next server.
   if(controller.signal.aborted&&!timedOut)break;
  }finally{clearTimeout(timer)}
 }
 if(seq===osmSeq)osmLoading=false;
 if(seq===osmSeq&&!success){
  osmLastKey='';showWarn(T('تعذر الوصول إلى خوادم OpenStreetMap حاليًا. ستظل طبقات Esri متاحة؛ أعد المحاولة لاحقًا أو استخدم بيانات OSM المحلية.','OpenStreetMap servers are currently unreachable. Esri overlays remain available; retry later or use local OSM data.'));
 }
}
map.on('moveend zoomend',()=>{clearTimeout(osmTimer);osmTimer=setTimeout(loadOsmViewport,850);if(map.hasLayer(armyMapIndex))renderArmyMapIndex()})
aerial.addTo(map);map.attributionControl.addAttribution('© OpenStreetMap contributors')
let roadOpacityValue=85,placeOpacityValue=90;map.getPane('osmPlacePane').style.opacity=String(placeOpacityValue/100)
function base(){const usePhoto=map.hasLayer(aerial);map.removeLayer(usePhoto?aerial:streets);(usePhoto?streets:aerial).addTo(map);tools()}

const armyMapIndex=L.layerGroup();
let armyIndexData=null,armyIndexLoading=false,armyIndexLastBounds='';
function armyMapCode(title){
 const m=String(title||'').match(/\b(?:N[GH]|S[GH])\s*\d{1,2}\s*-\s*\d{1,2}\b/i);
 return m?m[0].replace(/\s+/g,' ').toUpperCase():String(title||'').slice(0,24);
}
async function renderArmyMapIndex(){
 if(!map.hasLayer(armyMapIndex))return;
 if(!armyIndexData&&!armyIndexLoading){
  armyIndexLoading=true;
  try{const r=await fetch('map_index.json');if(!r.ok)throw Error('index unavailable');armyIndexData=await r.json()}
  catch(e){showWarn(T('تعذر تحميل فهرس الخرائط العسكرية.','Could not load the military map index.'))}
  finally{armyIndexLoading=false}
 }
 if(!armyIndexData)return;
 const b=map.getBounds(),sw=b.getSouthWest(),ne=b.getNorthEast(),key=[sw.lat,sw.lng,ne.lat,ne.lng].map(v=>v.toFixed(2)).join(',');
 if(key===armyIndexLastBounds)return;armyIndexLastBounds=key;armyMapIndex.clearLayers();
 let count=0;
 for(const f of armyIndexData.features||[]){
  const [lon,lat]=f.geometry.coordinates;
  if(!b.contains([lat,lon]))continue;
  const p=f.properties||{},code=armyMapCode(p.title)||p.name||'Map';
  const title=esc(p.title||code),url=/^https?:\/\//i.test(p.url||'')?p.url:'';
  // Approximate footprint for 1:250k-style North Africa sheet index; clearly labelled as indicative.
  const halfLon=.75,halfLat=.5;
  const bounds=[[Math.max(-89.9,lat-halfLat),lon-halfLon],[Math.min(89.9,lat+halfLat),lon+halfLon]];
  const rect=L.rectangle(bounds,{color:'#37d9d0',weight:1.6,opacity:.95,fill:false,fillOpacity:0});
  const link=url?'<button type="button" class="army-open-link">'+T('فتح / تنزيل الخريطة','Open / Download Map')+'</button>':T('الرابط غير متاح','Link unavailable');
  rect.bindPopup('<b>'+title+'</b><br><small>'+esc(code)+'</small><br><small>'+T('نطاق تقريبي للورقة؛ راجع حدود الخريطة الأصلية.','Approximate sheet footprint; verify against the original map.')+'</small><br>'+link);
  rect.on('popupopen',e=>{
   const btn=e.popup.getElement()?.querySelector('.army-open-link');
   if(!btn||!url)return;
   btn.onclick=async()=>{
    btn.disabled=true;
    btn.textContent=T('جاري فتح الرابط...','Opening link...');
    try{
     const result=await api('openMapUrl',{url});
     if(!result.opened)throw Error('open_failed');
     btn.textContent=T('تم فتح الرابط','Link opened');
    }catch(err){
     btn.disabled=false;
     btn.textContent=T('إعادة المحاولة','Try again');
     showWarn(T('تعذر فتح رابط الخريطة. تحقق من اتصال الإنترنت أو افتح رابط المصدر من جديد.','Could not open the map link. Check your internet connection or try opening the source link again.'));
    }
   };
  });
  rect.addTo(armyMapIndex);
  rect.on('click',()=>rect.openPopup());
  const label=L.marker([lat,lon],{keyboard:true,interactive:true,icon:L.divIcon({className:'army-sheet-label-marker',html:'<span>'+esc(code)+'</span>',iconSize:null})});
  label.on('click',()=>rect.openPopup());
  label.addTo(armyMapIndex);
  count++;
 }
 const status=$('armyIndexCount');if(status)status.textContent=T('الأوراق الظاهرة في الشاشة: ','Map sheets in view: ')+count;
}
function mapPanel(){const p=$('mapPanel');p.hidden=!p.hidden;if(p.hidden)return;const checked=(l)=>map.hasLayer(l);p.innerHTML='<div class="map-panel-head"><b>'+T('طبقات الخريطة','Map layers')+'</b><button id="closeMapPanel">×</button></div><label><input type="checkbox" id="satLayer" '+(checked(aerial)?'checked':'')+'> '+T('صور الأقمار الصناعية','Satellite imagery')+'</label><label><input type="checkbox" id="roadLayer" '+((checked(roadsOverlay)||checked(osmRoads))?'checked':'')+'> '+T('الطرق والشوارع','Roads & streets')+'</label><div class="map-slider"><span>'+T('شفافية الطرق','Road opacity')+' <output id="roadOpacityValue">'+roadOpacityValue+'%</output></span><input id="roadOpacity" type="range" min="0" max="100" value="'+roadOpacityValue+'"></div><label><input type="checkbox" id="placeLayer" '+((checked(placesOverlay)||checked(osmPlaces))?'checked':'')+'> '+T('أسماء المدن والحدود','City names & boundaries')+'</label><div class="map-slider"><span>'+T('وضوح الأسماء والحدود','Labels & boundaries opacity')+' <output id="placeOpacityValue">'+placeOpacityValue+'%</output></span><input id="placeOpacity" type="range" min="0" max="100" value="'+placeOpacityValue+'"></div><button id="resetMapLayers" class="wide">'+T('إعادة ضبط الطبقات','Reset map layers')+'</button><div class="map-source-box"><b>'+T('مصدر الطرق والأسماء','Roads & labels source')+'</b><label class="map-source-option"><input type="radio" name="mapDataSource" id="mapSourceOnline" value="online" checked><span>'+T('الخرائط المباشرة (افتراضي)','Online maps (default)')+'</span></label><label class="map-source-option"><input type="radio" name="mapDataSource" id="mapSourceLocal" value="local"><span>'+T('قاعدة GeoPackage المحلية (اختياري)','Local GeoPackage (optional)')+'</span></label><small>'+T('يتم استخدام الخرائط المباشرة افتراضيًا. اختر القاعدة المحلية فقط بعد تنزيلها لتصفح الطرق والأسماء دون اتصال.','Online maps are used by default. Choose local data only after downloading it to browse roads and labels offline.')+'</small></div><div class="offline-map-box"><b>'+T('خرائط دون اتصال','Offline map data')+'</b><small>'+T('تنزيل بيانات الطرق والأماكن المفتوحة لمصر من Geofabrik (حوالي 300 ميجابايت).','Download free Egypt roads and places data from Geofabrik (about 300 MB).')+'</small><button id="downloadOfflineMap" class="wide">'+T('تنزيل بيانات مصر للاستخدام دون اتصال','Download Egypt offline map data')+'</button><div id="offlineMapStatus" class="offline-map-status">'+T('لم يتم تنزيل البيانات بعد.','Data not downloaded yet.')+'</div></div><small>'+T('توفر Esri طبقة الطرق العامة، ويستكمل OpenStreetMap الطرق المحلية وأسماء الأماكن في الجزء الظاهر من الخريطة. يلزم اتصال بالإنترنت.','Esri provides the global transport overlay; OpenStreetMap supplements local roads and place names for the visible map area. Internet access is required.')+'</small><div class="map-panel-foot">© Esri · © OpenStreetMap contributors · Data: ODbL</div>';
$('closeMapPanel').onclick=()=>p.hidden=true;$('downloadOfflineMap').onclick=startOfflineMapDownload;
$('mapSourceOnline').onchange=()=>setMapDataSource('online');$('mapSourceLocal').onchange=()=>setMapDataSource('local');refreshOfflineMapStatus();$('satLayer').onchange=e=>{if(e.target.checked)map.addLayer(aerial);else map.removeLayer(aerial)};$('roadLayer').onchange=e=>{if(e.target.checked){map.addLayer(roadsOverlay);map.addLayer(osmRoads);loadOsmViewport()}else{map.removeLayer(roadsOverlay);map.removeLayer(osmRoads)}};$('placeLayer').onchange=e=>{if(e.target.checked){map.addLayer(placesOverlay);map.addLayer(osmPlaces);loadOsmViewport()}else{map.removeLayer(placesOverlay);map.removeLayer(osmPlaces)}};$('roadOpacity').oninput=e=>{roadOpacityValue=+e.target.value;roadsOverlay.setOpacity(roadOpacityValue/100);osmRoads.eachLayer(l=>{if(l.setStyle)l.setStyle({opacity:Math.max(.35,roadOpacityValue/100)})});$('roadOpacityValue').textContent=roadOpacityValue+'%'};$('placeOpacity').oninput=e=>{placeOpacityValue=+e.target.value;placesOverlay.setOpacity(placeOpacityValue/100);map.getPane('osmPlacePane').style.opacity=String(placeOpacityValue/100);$('placeOpacityValue').textContent=placeOpacityValue+'%'};$('resetMapLayers').onclick=()=>{roadOpacityValue=85;placeOpacityValue=90;roadsOverlay.setOpacity(.85);osmRoads.eachLayer(l=>{if(l.setStyle)l.setStyle({opacity:.85})});placesOverlay.setOpacity(.9);map.getPane('osmPlacePane').style.opacity='.9';map.addLayer(aerial);[roadsOverlay,osmRoads,placesOverlay,osmPlaces].forEach(l=>map.removeLayer(l));$('satLayer').checked=true;$('roadLayer').checked=false;$('placeLayer').checked=false;$('roadOpacity').value=85;$('placeOpacity').value=90;$('roadOpacityValue').textContent='85%';$('placeOpacityValue').textContent='90%';clearWarn()}}
async function refreshOfflineMapStatus(){
 const el=$('offlineMapStatus');if(!el)return;
 try{const st=await api('offlineMapStatus');el.textContent=st.status==='ready'?T('البيانات جاهزة دون اتصال: ','Offline data ready: ')+st.path:st.status==='downloading'?T('جاري التنزيل: ','Downloading: ')+st.progress+'%':st.status==='error'?T('فشل التنزيل: ','Download failed: ')+st.message:T('لم يتم تنزيل البيانات بعد.','Data not downloaded yet.')}
 catch(e){el.textContent=T('تعذر قراءة حالة التنزيل.','Could not read download status.')}
}
async function startOfflineMapDownload(){
 const b=$('downloadOfflineMap'),el=$('offlineMapStatus');if(!b)return;
 b.disabled=true;el.textContent=T('جاري بدء التنزيل...','Starting download...');
 try{await api('offlineMapDownload');await refreshOfflineMapStatus();const timer=setInterval(async()=>{await refreshOfflineMapStatus();const st=await api('offlineMapStatus').catch(()=>({}));if(st.status!=='downloading'&&st.status!=='queued'){clearInterval(timer);b.disabled=false;b.textContent=st.status==='ready'?T('البيانات تم تنزيلها','Data downloaded'):T('إعادة محاولة التنزيل','Retry download')}} ,1800)}
 catch(e){el.textContent=T('تعذر بدء التنزيل. تحقق من الاتصال.','Could not start download. Check connection.');b.disabled=false}
}
function formatDMS(value,axis,precision=1){
 const factor=10**precision,units=Math.round(Math.abs(value)*3600*factor);
 const d=Math.floor(units/(3600*factor)),m=Math.floor(units/(60*factor))%60,sec=(units%(60*factor))/factor;
 const h=axis==='lon'?(value<0?'W':'E'):(value<0?'S':'N');
 return d+'° '+String(m).padStart(2,'0')+'′ '+sec.toFixed(precision).padStart(precision?3+precision:2,'0')+'″ '+h;
}
function parseDMS(value,axis){
 const text=String(value).trim().toUpperCase();
 const match=text.replace(/[°′’'″"]/g,' ').trim().match(/^([+-]?\d+)\s+(\d+)\s+(\d+(?:\.\d+)?)\s*([NSEW])?$/);
 if(!match)throw Error('area');
 const [,d,m,s,h]=match,deg=Number(d),min=Number(m),sec=Number(s),max=axis==='lon'?180:90;
 if(h&&!(axis==='lon'?'EW':'NS').includes(h)||!Number.isInteger(deg)||min<0||min>=60||!Number.isInteger(min)||sec<0||sec>=60)throw Error('area');
 const abs=Math.abs(deg)+min/60+sec/3600;
 if(abs>max||h&&((d.startsWith('-')&&'NE'.includes(h))||(d.startsWith('+')&&'SW'.includes(h))))throw Error('area');
 return (h?'SW'.includes(h):d.startsWith('-'))?-abs:abs;
}
function parseBoundaryValue(value,axis,format){
 if(format==='dms')return parseDMS(value,axis);
 if(!String(value).trim()||!Number.isFinite(Number(value)))throw Error('area');
 return Number(value);
}
function displayCoord(p){
 lastCoordinate=p||lastCoordinate||map.getCenter();
 const {lat,lng}=lastCoordinate,lon=((lng+180)%360+360)%360-180;
 const shownLon=lon===-180&&lng>0?180:lon;
 const zone=Math.max(1,Math.min(60,Math.floor((shownLon+180)/6)+1));
 $('coords').textContent=(coordinateFormat==='dms'?formatDMS(lat,'lat')+'  '+formatDMS(shownLon,'lon'):lat.toFixed(6)+'  '+shownLon.toFixed(6))+' · UTM '+zone+(lat<0?'S':'N');
}
function ringArea(ring){
 let sum=0;for(let i=1;i<ring.length;i++){
  const [x,y]=ring[i-1],[u,v]=ring[i];let delta=u-x;
  if(delta>180)delta-=360;if(delta < -180)delta+=360;
  sum+=delta*Math.PI/180*(Math.sin(y*Math.PI/180)+Math.sin(v*Math.PI/180));
 }
 return Math.abs(sum)*6371**2/2;
}
function studyAreaKm2(g){
 if(!g)return null;
 if(g.type==='Feature')return studyAreaKm2(g.geometry);
 if(g.type==='FeatureCollection')return g.features.reduce((s,f)=>s+(studyAreaKm2(f)||0),0);
 if(g.type==='MultiPolygon')return g.coordinates.reduce((s,p)=>s+studyAreaKm2({type:'Polygon',coordinates:p}),0);
 if(g.type!=='Polygon'||!g.coordinates.length)return null;
 return Math.max(0,ringArea(g.coordinates[0])-g.coordinates.slice(1).reduce((s,r)=>s+ringArea(r),0));
}
function updateMapStatus(){
 const a=studyAreaKm2(region);$('areaReadout').hidden=a===null;
 $('areaReadout').textContent=a===null?'':T('المساحة: ','Area: ')+a.toLocaleString(ar?'ar-EG':'en-US',{minimumFractionDigits:2,maximumFractionDigits:2})+' '+T('كم²','km²');
 $('coordinateFormat').textContent=coordinateFormat==='dms'?'DMS':'DD';
 $('coordinateFormat').title=T('تبديل صيغة عرض الإحداثيات','Switch coordinate display format');
 $('coordinateFormat').setAttribute('aria-label',$('coordinateFormat').title);
 displayCoord();
}
function mapBadge(message,temporary=false){
 clearTimeout(badgeTimer);const b=$('badge');b.hidden=!message;b.textContent=message||'';
 if(temporary&&message)badgeTimer=setTimeout(()=>{b.hidden=true},4500);
}
function resetSearch(){
 if(hyperionSearchRunning)api('hyperionSearchStop').catch(()=>{});
 hyperionSearchUiSerial++;hyperionSearchRunning=false;lastHyperionSearchFingerprint=null;hyperionFocusedId=null;
 hyperScanSerial++;searchCompleted=false;emitDownloadPage=false;hyperionDownloadPage=false;hyperionSearchMessage='';rows=[];ids=[];count=0;estimateSerial++;
}
const drawing=L.layerGroup().addTo(map),outlines=L.layerGroup().addTo(map),style={color:'#00a88e',weight:3,fillOpacity:.2}
function area(g,fit=true){
 const changed=JSON.stringify(g)!==JSON.stringify(region);
 if(changed)resetSearch();
 if(!rewind&&region&&JSON.stringify(g)!==JSON.stringify(region)){past.push(region);future=[]}
 if(!rewind)restoreIds=[]
 drawing.clearLayers();outlines.clearLayers();mode='';points=[];region=g
 if(g){const l=L.geoJSON(g,{style}).addTo(drawing);if(fit)map.fitBounds(l.getBounds(),{padding:[65,65],maxZoom:14})}
 map.getContainer().style.cursor='';render()
}
function rect(a,b){if(a.lat===b.lat||a.lng===b.lng)return msg(T('اختر ركنين مختلفين','Choose two distinct corners'));area(L.rectangle([a,b]).toGeoJSON(8).geometry,false)}
function draw(which){
 if(mode==='poly'&&which==='poly'&&points.length>=3){area(L.polygon(points).toGeoJSON(8).geometry,false);return}
 area(null);mode=which;map.getContainer().style.cursor='crosshair';tools()
}
map.on('click',e=>{
 if(!mode){
  if(step===3&&dataType==='hyperspectral'&&hyperSensor==='hyperion'&&!hyperionDownloadPage)chooseHyperionFootprint(null,e);
  return
 }
 points.push(e.latlng)
 if(mode==='box'&&points.length===2){rect(...points);points=[];return}
 L.circleMarker(e.latlng,{radius:5,...style,fillOpacity:1}).addTo(drawing)
 if(points.length>1)L.polyline(points,style).addTo(drawing)
 tools()
})
let guide
map.on('mousemove',e=>{
 if(guide)drawing.removeLayer(guide)
 if(!mode||!points.length)return
 guide=(mode==='box'?L.rectangle([points[0],e.latlng],style):L.polyline([...points,e.latlng],style)).addTo(drawing)
})
function tools(){
 $('tools').hidden=false
 $('tools').innerHTML='<button id="box">'+T('▭ مستطيل','▭ Rectangle')+'</button><button id="poly">'+(mode==='poly'&&points.length>=3?T('✓ إنهاء','✓ Finish'):T('⬡ مضلع','⬡ Polygon'))+'</button><button id="clear">'+T('مسح','Clear')+'</button>'
 if(step!==1)$('tools').innerHTML=''
 $('tools').innerHTML+='<button id="base">'+(map.hasLayer(aerial)?T('خريطة الشوارع','Street map'):T('صور فضائية','Imagery'))+'</button><button id="armySheets" class="'+(map.hasLayer(armyMapIndex)?'on':'')+'">'+T('أوراق الخرائط','Map sheets')+'</button><button id="mapLayers">'+T('طبقات الخريطة','Map layers')+'</button>'
 $('base').onclick=base;$('armySheets').onclick=()=>{if(map.hasLayer(armyMapIndex)){map.removeLayer(armyMapIndex);armyMapIndex.clearLayers();armyIndexLastBounds=''}else{armyMapIndex.addTo(map);armyIndexLastBounds='';renderArmyMapIndex()}tools()};$('mapLayers').onclick=mapPanel
 if(step!==1){mapBadge('');return}
 $('box').onclick=()=>draw('box');$('poly').onclick=()=>draw('poly');$('clear').onclick=()=>area(null)
 if(mode)$(mode).className='on'
 mapBadge(mode==='box'?(points.length?T('انقر على الركن المقابل','Click the opposite corner'):T('انقر لاختيار الركن الأول','Click the first corner')):mode==='poly'?T('انقر لتحديد الرؤوس ثم اضغط إنهاء','Click vertices, then Finish'):region?T('✓ تم تحديد المنطقة','✓ Area selected'):T('حرّك الخريطة أو كبّرها لتحديد موقعك','Pan or zoom to your area'),!!region&&!mode)
}
const tip=s=>'<div class="tip"><b>✧ '+T('توصية','Recommendation')+'</b>'+s+'</div>'
const head=(a,b)=>'<h1>'+a+'</h1><p>'+b+'</p>'
function render(){closeGeoCalendar();
 hyperScanSerial++;
 persistWizard();
 $('projects').textContent=T('المشاريع','Projects')
 $('projects').disabled=busy||!!job?.busy
 $('jobs').textContent=T('التحميلات','Downloads');$('jobs').disabled=busy||!!job?.busy
 document.documentElement.dir=ar?'rtl':'ltr';document.documentElement.lang=ar?'ar':'en'
 $('lang').textContent=T('English','العربية');$('settings').textContent=T('⚙ الإعدادات','⚙ Settings')
 $('steps').innerHTML=[T('المنطقة','Area'),T('البيانات','Data'),T('المعاينة والتحميل','Preview & download')].map((s,i)=>'<div class="step-nav '+(step===i+1?'current':step>i+1?'completed':'')+'" data-step="'+(i+1)+'" role="button" tabindex="0" aria-current="'+(step===i+1?'step':'false')+'"><i>'+(step>i+1?'✓':i+1)+'</i>'+s+'</div>').join('<span></span>')
 const navigateToStep=target=>{
  if(target===step||busy||job?.busy)return;
  if(target>=2&&!region){msg(T('حدد منطقة الدراسة أولًا من صفحة المنطقة.','Select a study area on the Area page first.'));return}
  if(target===3&&!searchCompleted){msg(T('نفّذ البحث أولًا من صفحة البيانات.','Run Search from the Data page first.'));return}
  
  step=target;persistWizard();render();
 };
 $('steps').onclick=e=>{
  const el=e.target.closest('[data-step]');
  if(!el||!$('steps').contains(el))return;
  e.preventDefault();navigateToStep(Number(el.dataset.step));
 };
 $('steps').onkeydown=e=>{
  const el=e.target.closest('[data-step]');
  if(!el||!$('steps').contains(el))return;
  if(e.key==='Enter'||e.key===' '){e.preventDefault();navigateToStep(Number(el.dataset.step))}
 };
 $('back').hidden=step===1||!!job;$('back').textContent=T('السابق','Back')
 $('next').disabled=busy||(step===1&&!region)||(step===3&&!searchCompleted)||(step===3&&dataType==='hyperspectral'&&(hyperSensor==='hyperion'?(hyperionMetadataOnly||!ids.length): (hyperMetadataOnly||!ids.length)))
 $('next').textContent=step===2?T('بحث','Search'):step===3&&dataType==='hyperspectral'?(hyperSensor==='hyperion'?(hyperionDownloadPage?T('متابعة التنزيل','Download progress'):T('تنزيل منتجات Hyperion','Download Hyperion products')):(emitDownloadPage?T('العودة للمعاينة','Back to preview'):T('تنزيل منتجات EMIT والتحقق','Download EMIT products & verify'))):[null,T('التالي • اختيار البيانات','Next · Choose data'),T('بحث','Search'),T('تحميل الآن','Download now')][step]
 $('card').scrollTop=0;msg('');tools();outlines.clearLayers();releaseHyperionRenderer()
 if(step===1)first();else if(step===2)second();else if(job)progress();else if(dataType==='hyperspectral'&&hyperSensor==='hyperion'&&hyperionDownloadPage)hyperionDownloadProgressPage();else if(dataType==='hyperspectral'&&hyperSensor==='hyperion')hyperionReview();else if(dataType==='hyperspectral'&&emitDownloadPage)emitDownloadProgressPage();else if(dataType==='hyperspectral')hyperReview();else third()
 editable();if(step===1){geometryTools();moreTools()};updateMapStatus();setTimeout(()=>map.invalidateSize(),30)
}
function first(){
 const b=region?L.geoJSON(region).getBounds():null
 $('card').innerHTML=head(T('حدّد منطقة الدراسة','Choose your area'),T('ارسم على الخريطة، أو استخدم أحد الخيارات التالية.','Draw on the map or use one of the options below.'))+
 '<div class="row"><button id="extent">'+T('استخدام حدود الخريطة','Use map extent')+'</button><button id="import">'+T('استيراد حدود','Import area')+'</button></div><p class="tiny" dir="ltr">GeoJSON · KML / KMZ · SHP (.zip)</p>'+
 '<details '+(b?'open':'')+'><summary>'+T('حدود المنطقة بالإحداثيات','Area boundary coordinates')+' · WGS 84</summary>'+
 '<label for="boundaryFormat">'+T('صيغة الإحداثيات','Coordinate format')+'</label><select id="boundaryFormat"><option value="decimal">'+T('درجات عشرية (DD)','Decimal degrees (DD)')+'</option><option value="dms">'+T('درجات ودقائق وثوانٍ (DMS)','Degrees, minutes, seconds (DMS)')+'</option></select>'+
 '<div id="boundaryFields" dir="ltr">'+[0,2].map(i=>'<div class="row">'+[i,i+1].map(j=>'<div><label for="c'+j+'">'+[T('غرب','West'),T('جنوب','South'),T('شرق','East'),T('شمال','North')][j]+'</label><input id="c'+j+'" autocomplete="off"></div>').join('')+'</div>').join('')+'</div><small id="boundaryHint"></small><button class="wide" id="apply">'+T('تحديد المستطيل','Apply rectangle')+'</button></details>'+
 tip(T('اختَر «مستطيل» وانقر على ركنين متقابلين. الحدود الدقيقة تحسّن اختيار المشاهد. يتم تنزيل المشاهد كاملة دون قص.','Choose Rectangle and click two opposite corners. Precise boundaries improve matching. Full scenes download without clipping.'))
 $('extent').onclick=()=>area(L.rectangle(map.getBounds()).toGeoJSON(7).geometry,false)
 $('import').onclick=()=>$('file').click()
 const axis=i=>i%2?'lat':'lon';
 const values=b?[b.getWest(),b.getSouth(),b.getEast(),b.getNorth()]:[null,null,null,null];
 let displayed=[];
 function fill(){
  displayed=values.map((v,i)=>{
   const f=$('c'+i);f.type=boundaryFormat==='decimal'?'number':'text';f.step='any';
   f.placeholder=boundaryFormat==='decimal'?(i%2?'25.500000':'34.200000'):(i%2?'25° 30′ 00″ N':'34° 12′ 00″ E');
   f.value=v==null?'':boundaryFormat==='decimal'?String(v):formatDMS(v,axis(i),5);
   return f.value;
  });
  $('boundaryHint').textContent=boundaryFormat==='dms'?T('مثال: 34° 12′ 10″ E أو 34 12 10 E. استخدم W و S للقيم السالبة.','Example: 34° 12′ 10″ E or 34 12 10 E. Use W and S for negative values.'):'';
 }
 function read(){
  return values.map((v,i)=>{const raw=$('c'+i).value;if(raw===displayed[i])return v;if(!raw.trim())return null;return parseBoundaryValue(raw,axis(i),boundaryFormat)});
 }
 $('boundaryFormat').value=boundaryFormat;fill();
 $('boundaryFormat').onchange=()=>{
  try{const next=read();next.forEach((v,i)=>values[i]=v);boundaryFormat=$('boundaryFormat').value;fill();persistWizard();msg('')}
  catch(e){$('boundaryFormat').value=boundaryFormat;fault(e)}
 };
 $('apply').onclick=()=>{
  try{
   const [w,s,e,n]=read();
   if([w,s,e,n].some(v=>v===null)||!(w<e&&s<n&&w>=-180&&e<=180&&s>=-85&&n<=85&&e-w<=180))throw Error('area');
   area(L.rectangle([[s,w],[n,e]]).toGeoJSON(8).geometry)
  }catch(e){fault(e)}
 };

}
$('file').onchange=async e=>{
 const f=e.target.files[0];if(!f)return
 e.target.value='';if(f.size>8500000)return msg(T('الحد الأقصى 8 ميجابايت','8 MB limit'))
 const reader=new FileReader()
 reader.onload=async()=>{try{area(await api('import',{name:f.name,data:reader.result.split(',')[1]}))}catch(e){fault(e)}}
 reader.readAsDataURL(f)
}
function select(id,title,options){
 return '<label for="'+id+'">'+title+'</label><select id="'+id+'">'+Object.entries(options).map(([k,v])=>'<option value="'+k+'" '+(q[id]==k?'selected':'')+'>'+v+'</option>').join('')+'</select>'
}
function bandInfo(){
 let b=[],note='',p=q.product,ls=String(q.ls);
 const add=(g,n,r)=>b.push([g,n,r]);
 if(q.sensor==='a'){
  if(['AST_L1T','AST_07','AST_07XT','AST_09','AST_09XT'].includes(p)){add('VNIR','B1, B2, B3N','15 m');add('SWIR','B4–B9','30 m')}
  if(['AST_L1T','AST_09T','AST_05'].includes(p))add('TIR','B10–B14','90 m');
  note=T('العدد الفعلي يعتمد على المشهد؛ لا يوجد B3B في L1T.','Actual availability varies; no B3B in L1T.');
 }else if(q.sensor==='s1'){add('SAR','VV / VH / HH / HV','RTC 10 m*');note=T('حسب نمط التصوير والاستقطاب.','Depends on mode and polarization.')}
 else if(q.sensor==='s2'){
  if(p==='visual')add('RGB','B4 / B3 / B2','10 m');
  else if(q.provider==='hls'){add('VNIR','B1–B4, B8, B8A','30 m');add('Red Edge','B5–B7','30 m');add('Water vapor','B9','30 m');add('Cirrus','B10','30 m');add('SWIR','B11–B12','30 m')}
  else{add('VNIR','B1 / B2–B4 / B8 / B8A','60 / 10 / 10 / 20 m');add('Red Edge','B5–B7','20 m');add('Water vapor','B9','60 m');add('SWIR','B11–B12','20 m');if(p==='l1c')add('Cirrus','B10','60 m');else note='L2A: no B10 (Cirrus)'}
 }else if(q.provider==='hls'){add('VNIR','B1–B5','30 m');add('SWIR','B6–B7','30 m');add('Cirrus','B9','30 m');add('TIR','B10–B11','30 m (resampled)')}
 else if(p==='mss'){add('VNIR',ls==='4'||ls==='5'?'B1–B4':ls==='any'?'B4–B7 (1–3) / B1–B4 (4–5)':'B4–B7','60 m')}
 else if(ls==='any'){note=T('اختر مهمة Landsat لعرض أرقام الباندات بدقة.','Choose a Landsat mission for exact band numbers.');add('VNIR / SWIR / TIR',p==='l1'?'TM / ETM+ / OLI + TIRS':'SR / ST','30 m');if(p==='l1')add('PAN / Cirrus','7–9 / 8–9','15 / 30 m')}
 else if(['4','5','7'].includes(ls)){add('VNIR','B1–B4','30 m');add('SWIR','B5, B7','30 m');add(p==='l1'?'TIR':'ST',p==='l1'?(ls==='7'?'B6 VCID 1 / 2':'B6'):'ST_B6',ls==='7'?'60 → 30 m':'120 → 30 m');if(p==='l1'&&ls==='7')add('PAN','B8','15 m')}
 else{add('VNIR','B1–B5','30 m');add('SWIR','B6–B7','30 m');if(p==='l1'){add('PAN','B8','15 m');add('Cirrus','B9','30 m');add('TIR','B10–B11','100 → 30 m')}else{add('ST','ST_B10','100 → 30 m');note='L2SR: no ST; L2SP: ST_B10. No B8/B9/B11.'}}
 return '<div class="tip"><strong>'+T('الباندات حسب المنتج','Expected product bands')+'</strong>'+b.map(x=>'<small dir="ltr" style="display:block">'+esc(x.join(' · '))+'</small>').join('')+(note?'<small>'+esc(note)+'</small>':'')+'</div>';
}
function second(){
 // Normalize saved projects from older versions.
 if(q.sensor==='mx'){q.sensor='s2';q.provider='aws';q.product='visual';q.mode='visual';merge=true}
 if(dataType==='hyperspectral'){
  const isHyperion=hyperSensor==='hyperion';
  const from=isHyperion?hyperionStart:emitStart,to=isHyperion?hyperionEnd:emitEnd,dateMin=defaultStartForSelection(),dateMax=defaultEndForSelection();
  $('card').innerHTML=head(T('اختَر البيانات','Choose your data'),T('حدد المستشعر والمنتج والملفات والفترة الزمنية.','Choose the sensor, product, files and date range.'))+
   '<label>'+T('نوع البيانات','Data type')+'</label><select id="dataType"><option value="multispectral">'+T('متعدد الأطياف','Multispectral')+'</option><option value="hyperspectral" selected>'+T('فائق الأطياف','Hyperspectral')+'</option></select>'+
   '<label>'+T('القمر الصناعي / المستشعر','Satellite / Sensor')+'</label><select id="hyperSensor"><option value="emit" '+(!isHyperion?'selected':'')+'>NASA – EMIT</option><option value="hyperion" '+(isHyperion?'selected':'')+'>USGS – EO-1 Hyperion</option></select>'+
   (isHyperion?'<label>'+T('مستوى المعالجة المفضل','Preferred processing level')+'</label><select id="hyperionLevel"><option value="auto">'+T('أي منتج متاح (موصى به)','Any available product (recommended)')+'</option><option value="all" '+(hyperionLevelPreference==='all'?'selected':'')+'>'+T('كل المنتجات المتاحة','All available products')+'</option><option value="l1t" '+(hyperionLevelPreference==='l1t'?'selected':'')+'>L1T · '+T('تصحيح تضاريسي دقيق','Precision terrain corrected')+'</option><option value="l1gst" '+(hyperionLevelPreference==='l1gst'?'selected':'')+'>L1Gst · '+T('تصحيح تضاريسي منهجي','Systematic terrain corrected')+'</option><option value="l1r" '+(hyperionLevelPreference==='l1r'?'selected':'')+'>L1R · '+T('تصحيح إشعاعي فقط (HDF)','Radiometric only (HDF)')+'</option></select>':
   '<label>'+T('مستوى المعالجة / المنتج','Processing level / product')+'</label><select id="hyperProduct"><option value="emit_l2a" '+(hyperProduct==='emit_l2a'?'selected':'')+'>EMIT L2A • '+T('انعكاس سطحي','Surface reflectance')+'</option></select>')+
   hyperspectralBandInfo()+
   (isHyperion?'<small>'+T('يستخدم Hyperion حساب USGS M2M المحفوظ في الإعدادات. يلزم تفعيل صلاحية M2M Download في حساب USGS لإتمام التنزيل.','Hyperion uses the saved USGS M2M account in Settings. The USGS account must have M2M Download permission to retrieve products.')+'</small>':
   '<small>'+T('تتم إدارة مصادقة NASA Earthdata من الإعدادات، ويلزم رمز صالح للتنزيل.','NASA Earthdata authentication is managed from Settings. A valid token is required for download.')+'</small>')+
   (isHyperion?'<fieldset class="hyper-required-files"><legend>'+T('الملفات والبيانات المطلوبة','Required data')+'</legend><div class="hyper-band-row"><b>VNIR</b> · B008–B057 · 50 '+T('قناة معايرة','calibrated channels')+'</div><div class="hyper-band-row"><b>SWIR</b> · B077–B224 · 148 '+T('قناة معايرة','calibrated channels')+'</div><label><input type="checkbox" checked disabled> '+T('كل القنوات المعايرة ضمن منتج المشهد المختار','All calibrated channels in the selected scene product')+'</label><label><input type="checkbox" id="hyperionBandNumberPrefix" '+(q.prefix!==false?'checked':'')+'> '+T('إضافة رقم الباند قبل الاسم الأصلي (B008)','Prefix band number before original filename (B008)')+'</label><label><input type="checkbox" id="hyperionSpectralTypePrefix" '+(q.spectralTypePrefix!==false?'checked':'')+'> '+T('إضافة النوع الطيفي (VNIR / SWIR)','Add spectral type (VNIR / SWIR)')+'</label><label><input type="checkbox" id="hyperionQualityScreening" '+(hyperionQualityScreening?'checked':'')+'> '+T('فحص جودة الباندات بعد التنزيل','Screen band quality after download')+'</label><label>'+T('مستوى فحص الجودة','Quality screening level')+'</label><select id="hyperionQualityLevel" '+(!hyperionQualityScreening?'disabled':'')+'><option value="basic" '+(hyperionQualityLevel==='basic'?'selected':'')+'>Basic</option><option value="standard" '+(hyperionQualityLevel==='standard'?'selected':'')+'>Standard</option><option value="advanced" '+(hyperionQualityLevel==='advanced'?'selected':'')+'>Advanced</option></select><label><input type="checkbox" id="hyperionQualityFilenameStatus" '+(hyperionQualityFilenameStatus?'checked':'')+'> '+T('إضافة حالة الجودة إلى اسم الملف','Add quality status to filename')+'</label><label><input type="checkbox" id="hyperionQualityReport" '+(hyperionQualityReport?'checked':'')+'> '+T('إنشاء تقرير جودة CSV عند إجراء الفحص','Generate CSV quality report when screening runs')+'</label><label><input id="hyperionMetaOnly" type="checkbox" '+(hyperionMetadataOnly?'checked':'')+'> '+T('البيانات الوصفية فقط','Metadata only')+'</label><small>'+T('تُعرض خيارات المنتجات والملفات التي يعيدها USGS لكل مشهد بعد البحث. الاختيارات الفعلية تعتمد على المنتج المتاح في الكتالوج. فحص الجودة لا يحذف أي باند تلقائيًا.','The actual product and file options returned by USGS for each scene are shown after search. Quality screening never deletes source bands automatically; Advanced SNR is an image-derived proxy, not laboratory sensor SNR.')+'</small></fieldset>':
   '<fieldset class="hyper-required-files"><legend>'+T('الملفات المطلوبة','Required files')+'</legend><label><input type="checkbox" checked disabled> EMIT_L2A_RFL</label><label><input type="checkbox" checked disabled> EMIT_L2A_RFLUNCERT</label><label><input type="checkbox" checked disabled> EMIT_L2A_MASK</label><label><input id="hyperMetaOnly" type="checkbox" '+(hyperMetadataOnly?'checked':'')+'> '+T('البيانات الوصفية فقط','Metadata only')+'</label><small>'+T('التحقق الكامل من منتج EMIT يتطلب ملفات RFL وRFLUNCERT وMASK الثلاثة معًا.','Full EMIT product verification requires all three RFL, RFLUNCERT and MASK files.')+'</small></fieldset>')+
   (isHyperion?'': '<label><input type="checkbox" disabled> '+T('إضافة رقم القناة الطيفية عند تصدير أسماء الباندات (N/A)','Prefix exported spectral band names (N/A)')+'</label><label><input type="checkbox" disabled> '+T('ملفات مساعدة إضافية (N/A)','Additional ancillary files (N/A)')+'</label>')+
   '<div class="row"><div><label for="start">'+T('من','From')+'</label>'+dateField('start',from,dateMin,dateMax)+'</div><div><label for="end">'+T('إلى','To')+'</label>'+dateField('end',to,dateMin,dateMax)+'</div></div>'+
   (isHyperion?'<label>'+T('الحد الأقصى لسحب المشهد (%)','Maximum scene cloud (%)')+'</label><input type="text" value="N/A" disabled><small>'+T('لا يفترض البرنامج توفر نسبة سحب موحدة في كتالوج Hyperion؛ تُعرض القيمة فقط إذا أعادها USGS.','GeoSat does not assume a standardized Hyperion catalog cloud percentage; it displays one only when USGS supplies it.')+'</small>':
   '<label>'+T('الحد الأقصى لسحب المشهد (%)','Maximum scene cloud (%)')+'</label><input type="text" value="N/A" disabled><small>'+T('لا يوفر كتالوج EMIT نسبة سحب موحدة مماثلة لمنتجات Multispectral؛ تُراجع أقنعة الجودة بعد التنزيل.','The EMIT catalog does not provide a directly comparable scene-cloud percentage; quality masks are checked after download.')+'</small>')+
   tip(isHyperion?T('التوصية: ابدأ بالفترة التاريخية الكاملة من 2001 إلى 2017، واختر Any available product. ستظهر مستويات المعالجة والملفات الفعلية بعد البحث.','Recommendation: start with the historical mission period (2001–2017) and choose Any available product. Actual processing levels and files are discovered after search.'):T('التوصية: ابدأ بفترة زمنية قصيرة. ستُنزل ملفات المنتج الثلاثة معًا لضمان اكتمال التحقق.','Recommendation: start with a short date range. All three product files are downloaded together for complete validation.'))+
    '<section class="search-options-inline"><h3>'+T('خيارات البحث والتسمية','Search & naming options')+'</h3>'+
   (isHyperion?'<label><input id="hyperionAllIntersecting" type="checkbox" '+(hyperionAllIntersecting?'checked':'')+'> '+T('إظهار كل المشاهد المتقاطعة مع المنطقة المحددة','Show all scenes intersecting the selected area')+'</label><small>'+T('يُعرض كل مشهد يتقاطع مع المنطقة بمساحة موجبة حتى لو كانت نسبة التغطية صغيرة؛ يتجاوز هذا الخيار حد النتائج اليدوي.','Includes every scene with positive-area overlap, even very small coverage; overrides the manual result limit.')+'</small>':'')+
   '<label for="limit">' +T('الحد الأقصى لنتائج البحث','Maximum search results')+'</label><input id="limit" type="number" min="1" max="50000" step="1" '+(isHyperion&&hyperionAllIntersecting?'disabled':'')+' value="'+Math.max(1,Math.min(50000,Number(q.limit)||50))+'"><small>'+T('أدخل العدد المطلوب؛ الحد التشغيلي الآمن 50000 مشهد.','Enter the requested count; the safe operational ceiling is 50000 scenes.')+'</small></section>';
  $('dataType').onchange=()=>{dataType=$('dataType').value;applyDefaultDateRange();resetSearch();second()};
  $('hyperSensor').onchange=()=>{hyperSensor=$('hyperSensor').value;applyDefaultDateRange();resetSearch();second()};
  if($('hyperProduct'))$('hyperProduct').onchange=()=>{hyperProduct=$('hyperProduct').value;applyDefaultDateRange();resetSearch();second()};
  if($('hyperionLevel'))$('hyperionLevel').onchange=()=>{hyperionLevelPreference=$('hyperionLevel').value;resetSearch();persistWizard()};
  if($('hyperMetaOnly'))$('hyperMetaOnly').onchange=()=>{hyperMetadataOnly=$('hyperMetaOnly').checked;persistWizard()};
  if($('hyperionMetaOnly'))$('hyperionMetaOnly').onchange=()=>{hyperionMetadataOnly=$('hyperionMetaOnly').checked;persistWizard()};
  $('start').onchange=()=>commitDateField('start');$('start').onkeydown=e=>{if(e.key==='Enter')$('start').blur()};
  $('end').onchange=()=>commitDateField('end');$('end').onkeydown=e=>{if(e.key==='Enter')$('end').blur()};
  for(const n of ['start','end']){bindGeoCalendar(n)}
  bindHyperionQuality();
  if($('hyperionAllIntersecting'))$('hyperionAllIntersecting').onchange=()=>{hyperionAllIntersecting=$('hyperionAllIntersecting').checked;$('limit').disabled=hyperionAllIntersecting;resetSearch();persistWizard()};
  $('limit').onchange=()=>{q.limit=Math.max(1,Math.min(50000,Math.floor(+$('limit').value||50)));$('limit').value=q.limit;resetSearch();persistWizard()};
  return;
 }
 const radar=q.sensor==='s1',aster=q.sensor==='a',landsat=q.sensor==='l',dateMin=defaultStartForSelection(),dateMax=defaultEndForSelection();
 const sources={s2:{aws:'AWS • Earth Search',cdse:'Copernicus Data Space (free account)',pc:'Microsoft Planetary Computer',hls:'NASA Earthdata • HLS S30 (30 m)'},a:{nasa:'NASA Earthdata'},s1:{pc:'Microsoft Planetary Computer'},l:{pc:'Microsoft Planetary Computer',usgs:'USGS LandsatLook • Level-1 (free account)',...(['5','7','1','2','3','4'].includes(q.ls)?{}:{hls:'NASA Earthdata • HLS L30 (8/9 · 30 m)'})}}[q.sensor];
 if(!sources[q.provider])q.provider=Object.keys(sources)[0];
 const products=aster?{AST_L1T:'L1T • Registered radiance (V004)',AST_07XT:'L2 • Surface reflectance, crosstalk corrected (AST_07XT)',AST_07:'L2 • Surface reflectance (AST_07)',AST_09T:'L2 • Surface radiance TIR (AST_09T)',AST_05:'L2 • Surface emissivity (AST_05)',AST_09:'L2 • Surface radiance (AST_09)',AST_09XT:'L2 • Crosstalk corrected radiance (AST_09XT)'}:radar?{rtc:'RTC • Terrain corrected'}:q.provider==='hls'?{hls:'HLS v2.0 • Surface reflectance (30 m)'}:landsat?(q.provider==='usgs'?{l1:'Collection 2 • Level-1 (TM / ETM+ / OLI / TIRS)',mss:'Collection 2 • Level-1 MSS (Landsat 1–5)'}:{l2:'Collection 2 • Level-2',mss:'Collection 2 • Level-1 MSS (Landsat 1–5)'}):q.provider==='cdse'?{l1c:'L1C • TOA reflectance (13 bands)',l2a:'L2A • Surface reflectance (12 bands)'}:q.provider==='aws'?{l2a:'L2A • Surface reflectance',c1:'L2A • Collection 1',visual:T('Sentinel-2 RGB • صورة ملونة مصححة 10 م','Sentinel-2 RGB • corrected 10 m GeoTIFF')}:{l2a:'L2A • Surface reflectance'};
 if(!products[q.product])q.product=Object.keys(products)[0];
 const visual=q.product==='visual';
 const groupOptions=radar||visual?[]:aster?(['AST_07','AST_07XT','AST_09','AST_09XT'].includes(q.product)?['vnir','swir']:['AST_09T','AST_05'].includes(q.product)?['tir']:['vnir','swir','tir']):landsat?(q.product==='mss'?['vnir']:q.product==='l1'?['vnir','swir','tir',...(['4','5'].includes(q.ls)?[]:['pan']),...(['4','5','7'].includes(q.ls)?[]:['cirrus'])]:q.provider==='hls'?['vnir','swir','tir','cirrus']:['vnir','swir','tir']):['vnir','swir','rededge','water',...((q.product==='l1c'||q.provider==='hls')?['cirrus']:[])];
 if(!Array.isArray(q.groups))q.groups=q.mode==='rgb'?['vnir']:['vnir','swir'];
 q.groups=q.groups.filter(g=>groupOptions.includes(g));
 if(!q.groups.length&&groupOptions.length&&q.mode!=='meta'&&q.mode!=='all')q.groups=[...groupOptions];
 if(visual)q.mode='visual';else if(q.mode==='visual')q.mode='groups';else if(radar&&q.mode!=='meta')q.mode='all';else if(!['meta','all','groups'].includes(q.mode))q.mode='groups';
 q.cloud=Math.min(30,Math.max(0,Number(q.cloud)||0));q.limit=Math.min(50000,Math.max(1,Math.floor(Number(q.limit)||50)));
 if(landsat&&q.product==='mss'&&!['any','1','2','3','4','5'].includes(String(q.ls)))q.ls='any';
 if(landsat&&q.product!=='mss'&&!['any','4','5','7','8','9'].includes(String(q.ls)))q.ls='any';
 const groupsHTML=visual?'<p class="tip">'+T('صورة RGB جغرافية مصححة، للعرض والخرائط وليست باندات انعكاس علمية.','Georeferenced corrected RGB, for visual mapping rather than scientific reflectance bands.')+'</p>':
 '<fieldset id="bandGroups"><legend>'+T('الملفات المطلوبة','Required files')+'</legend>'+groupOptions.map(g=>'<label><input type="checkbox" data-group="'+g+'" '+(q.mode!=='meta'&&(q.mode==='all'||q.groups.includes(g))?'checked':'')+'> '+g.toUpperCase()+'</label>').join('')+'<label><input id="allBands" type="checkbox" '+(q.mode==='all'?'checked':'')+'> '+(radar?'All polarizations':'All bands')+'</label><label><input type="checkbox" id="metaOnly" '+(q.mode==='meta'?'checked':'')+'> '+T('البيانات الوصفية فقط','Metadata only')+'</label><small>'+T('تُحفظ البيانات الوصفية تلقائيًا. الملفات المساعدة اختيارية.','Metadata always saved. Auxiliary files optional.')+'</small></fieldset>';
 $('card').innerHTML=head(T('اختَر البيانات','Choose your data'),T('حدد المصدر ومستوى المعالجة والباندات.','Choose source, processing level and bands.'))+'<label>'+T('نوع البيانات','Data type')+'</label><select id="dataType"><option value="multispectral" selected>Multispectral</option><option value="hyperspectral">Hyperspectral</option></select>'+
 select('sensor',T('القمر الصناعي','Satellite'),{s2:'Sentinel-2',l:'Landsat',a:'ASTER',s1:'Sentinel-1'})+
 select('provider',T('مصدر التحميل','Download source'),sources)+select('product',T('مستوى المعالجة / المنتج','Processing level / product'),products)+
 (landsat?select('ls',T('إصدار لاندسات','Landsat mission'),q.product==='mss'?{any:T('الكل حسب المصدر','All available'),1:'Landsat 1 MSS',2:'Landsat 2 MSS',3:'Landsat 3 MSS',4:'Landsat 4 MSS',5:'Landsat 5 MSS'}:{any:T('الكل حسب المصدر','All available'),4:'Landsat 4 TM',5:'Landsat 5 TM',7:'Landsat 7 ETM+',8:'Landsat 8',9:'Landsat 9'}):'')+
 bandInfo()+ '<small>'+(q.provider==='cdse'?T('حساب Copernicus مجاني مطلوب للتنزيل. أدخله في الإعدادات.','Free Copernicus account required. Enter in Settings.'):q.provider==='usgs'?T('حساب USGS مجاني مطلوب للتنزيل. أدخله في الإعدادات (لهذه الجلسة فقط).','Free USGS account required for download. Enter in Settings (session only).'):aster||q.provider==='hls'?T('حساب مجاني ورمز NASA مطلوبان','Free NASA account and token required'):T('وصول عام دون حساب','Public · no login'))+'</small>'+groupsHTML+
 '<label><input id="prefixChoice" type="checkbox" '+(q.prefix!==false?'checked':'')+'> '+T('إضافة رقم الباند قبل اسم الملف الأصلي','Prefix original filename with band number')+'</label><label><input id="spectralTypeChoice" type="checkbox" '+(q.spectralTypePrefix!==false?'checked':'')+'> '+T('إضافة النوع الطيفي قبل الاسم الأصلي (VNIR / SWIR / TIR وغيرها)','Prefix filename with spectral type (VNIR / SWIR / TIR etc.)')+'</label><label><input id="auxChoice" type="checkbox" '+(q.aux?'checked':'')+'> '+T('تحميل الملفات المساعدة (QA وغيرها)','Download auxiliary files (QA etc.)')+'</label>'+
 '<div class="row">'+['start','end'].map((x,i)=>'<div><label for="'+x+'">'+(i?T('إلى','To'):T('من','From'))+'</label>'+dateField(x,q[x],dateMin,defaultEndForSelection())+'</div>').join('')+'</div>'+
 (radar?'': '<label for="cloud">'+T('الحد الأقصى لسحب المشهد (%)','Maximum scene cloud (%)')+'</label><input id="cloud" type="number" min="0" max="30" step="1" value="'+q.cloud+'">')+
 tip(aster?T('لبيانات SWIR اختَر مشاهد قبل أبريل 2008. مستويات L2 منتجات مختلفة عن L1T؛ لاختيار الـ14 باند اختر L1T.','For SWIR use scenes before April 2008. L2 products are distinct from L1T; choose L1T for all 14 bands.'):radar?T('راجع المدار والاستقطاب قبل الدمج.','Check orbit and polarization before merging.'):T('ابدأ بفترة قصيرة وسحب قليلة.','Start with a short time range and low cloud.'))+
 '<section class="search-options-inline"><h3>'+T('خيارات البحث والتسمية','Search & naming options')+'</h3><label for="limit">'+T('الحد الأقصى لنتائج البحث','Maximum search results')+'</label><input id="limit" type="number" min="1" max="50000" step="1" value="'+Math.max(1,Math.min(50000,Number(q.limit)||50))+'"></section>';
 if(q.prefix===undefined)q.prefix=true;if(q.spectralTypePrefix===undefined)q.spectralTypePrefix=true;$('auxChoice').onchange=()=>q.aux=$('auxChoice').checked;
 $('prefixChoice').onchange=()=>q.prefix=$('prefixChoice').checked;if($('spectralTypeChoice'))$('spectralTypeChoice').onchange=()=>q.spectralTypePrefix=$('spectralTypeChoice').checked;
 $('limit').onchange=()=>{q.limit=Math.max(1,Math.min(50000,Math.floor(+$('limit').value||50)));$('limit').value=q.limit;resetSearch();persistWizard()};
 if($('cloud'))$('cloud').onchange=()=>{$('cloud').value=q.cloud=Math.min(30,Math.max(0,+$('cloud').value||0));resetSearch();persistWizard()};
 for(const n of ['start','end']){$(n).onchange=()=>commitDateField(n);$(n).onkeydown=e=>{if(e.key==='Enter')$(n).blur()};bindGeoCalendar(n)}
 if(!visual){
 const controls=[...$('bandGroups').querySelectorAll('[data-group]')];
 for(const el of controls)el.onchange=()=>{if(q.mode==='all')q.groups=groupOptions.slice();q.mode='groups';q.groups=controls.filter(c=>c.checked).map(c=>c.dataset.group);if(!q.groups.length)q.mode='meta';resetSearch();second()};
 $('allBands').onchange=()=>{q.mode=$('allBands').checked?'all':groupOptions.length?'groups':'meta';q.groups=groupOptions.slice();resetSearch();second()};
 $('metaOnly').onchange=()=>{q.mode=$('metaOnly').checked?'meta':radar?'all':'groups';resetSearch();second()};
 }
 $('sensor').onchange=()=>{q.sensor=$('sensor').value;q.product='';q.provider='';q.mode=q.sensor==='s1'?'all':'groups';q.groups=['vnir','swir'];q.cloud=10;strict=false;qualityLevel='disabled';merge=false;applyDefaultDateRange();resetSearch();second()};
 $('provider').onchange=()=>{q.provider=$('provider').value;q.product='';q.mode='groups';strict=false;qualityLevel='disabled';applyDefaultDateRange();resetSearch();second()};
 $('product').onchange=()=>{q.product=$('product').value;q.mode=q.product==='visual'?'visual':'groups';strict=false;qualityLevel='disabled';applyDefaultDateRange();resetSearch();second()};
 $('dataType').onchange=()=>{dataType=$('dataType').value;applyDefaultDateRange();resetSearch();second()};
 if($('ls'))$('ls').onchange=()=>{q.ls=$('ls').value;applyDefaultDateRange();resetSearch();second()};
}
function noMatchingScenesMessage(d){
 const generic=T('اكتمل البحث لكن لا توجد مشاهد مطابقة. عد إلى Data لتعديل الفترة أو الخيارات.','Search completed but no matching scenes were found. Return to Data to adjust the date range or options.');
 if(dataType==='hyperspectral'&&hyperSensor==='hyperion'&&d?.truncated)return T('البحث جزئي؛ لم يتم العثور على مشاهد مؤكدة ضمن السجلات المفحوصة. راجع تقرير الفحص.','Search incomplete; no verified scenes in scanned records. Review diagnostics.');
 if(q.sensor!=='l'||q.provider!=='usgs'||!d)return generic;
 const total=Number(d.catalogCandidates??d.sourceItemsReturned??0);
 const mission=Number(d.missionCandidates??d.sourceItemsReturned??0);
 const returned=Number(d.returned??0);
 const cloud=Number(d.cloudFiltered??0);
 const outside=Number(d.outsideAOI??0);
 if(total===0)return T('USGS LandsatLook لم يُرجع أي سجلات للمنطقة والفترة المحددتين. راجع حدود المنطقة والتاريخ، ثم أعد المحاولة.','USGS LandsatLook returned zero catalog records for the selected area and date range. Check the AOI and dates, then retry.');
 if(mission===0)return T('أعاد كتالوج USGS عدد ','USGS catalog returned ')+total+T(' سجلًا، لكن لم يطابق أي سجل مهمة Landsat المختارة. تمت مراجعة platform ومعرّفات المشاهد.',' records, but none matched the selected Landsat mission. Platform and scene identifiers were checked.');
 if(Number(d.productFiltered||0)>0&&returned===0)return T('تم العثور على مشاهد، لكن لم تتوافق مع نوع المنتج المختار (MSS أو TM/ETM+/OLI/TIRS). راجع إصدار Landsat ومستوى المعالجة.','Scenes were found, but none matched the selected product family (MSS or TM/ETM+/OLI/TIRS). Check the Landsat mission and processing level.');
 if(cloud>0&&returned===0)return T('أعاد USGS ','USGS returned ')+mission+T(' مشهدًا، لكن تم استبعاد ',' scenes, but ')+cloud+T(' بسبب حد السحب المختار. ارفع حد السحب أو وسّع الفترة.',' were excluded by the selected cloud threshold. Increase the cloud limit or widen the date range.');
 if(outside>0&&returned===0)return T('تم العثور على ','Found ')+mission+T(' مشهدًا في الكتالوج، لكن لا يتقاطع أي منها مع حدود منطقة الدراسة. راجع الإحداثيات أو وسّع المنطقة.',' catalog scenes, but none intersect the study area. Check the coordinates or widen the AOI.');
 if(Number(d.missingGeometry||0)>0||Number(d.missingDate||0)>0)return T('أعاد USGS سجلات، لكن تعذر قراءة تاريخ أو حدود بعض المشاهد. تم تسجيل عدد السجلات المتأثرة في التشخيص.','USGS returned records, but some scenes had unreadable dates or footprints. The affected records are counted in diagnostics.');
 if(d.candidateCapReached)return T('تم فحص عدد كبير من سجلات USGS دون العثور على مشاهد كافية للمهمة المختارة. جرّب فترة زمنية أقصر أو منطقة أصغر.','GeoSat scanned many USGS records without finding enough scenes for the selected mission. Try a shorter date range or smaller AOI.');
 return generic;
}

function showHyperionSearchProgress(status){
 const msgEl=$('msg');if(!msgEl)return;
 const progress=status?.progress||{};
 const stageNames={coverage_index:T('حدود التغطية الرسمية','Official coverage polygons'),footprint_verification:T('التحقق من حدود المشاهد','Verifying scene footprints'),authentication:T('التحقق من الحساب','Authentication'),dataset_discovery:T('اكتشاف المجموعات','Dataset discovery'),catalog_search:T('البحث في الكتالوج','Catalog search'),catalog_pagination:T('صفحات الكتالوج','Catalog pagination'),product_discovery:T('فحص المنتجات','Product discovery'),stopping:T('جارٍ الإيقاف','Stopping')};
 const route=progress.route==='date_only'?T(' · بحث بديل بالتاريخ',' · Date-only fallback'):progress.route==='unfiltered_catalog'?T(' · فحص كتالوج المشاهد دون مرشح',' · Unfiltered public catalog fallback'):'';
 const stage=(stageNames[status?.stage]||T('البحث','Searching'))+route;
 const detail=progress.pagesCompleted?' · '+progress.pagesCompleted+' '+T('صفحة','pages')+' · '+(progress.recordsCollected||0)+' '+T('سجل','records')+(progress.verifiedScenes!=null?' · '+progress.verifiedScenes+' '+T('مشهد مؤكد','verified scenes'):''):progress.batchesTotal?' · '+(progress.batchesCompleted||0)+'/'+progress.batchesTotal+' '+T('دفعات المنتجات','product batches'):'';
 const elapsed=status?.startedAt?Math.max(0,Math.round((Date.now()-new Date(status.startedAt).getTime())/1000)):0;
 msgEl.innerHTML='<span>'+esc(T('جارٍ البحث في كتالوج Hyperion: ','Searching Hyperion catalog: ')+stage+detail+' · '+elapsed+'s'+(progress.estimatedRemainingSeconds!=null?' · '+T('تقدير الحد الأقصى للوقت المتبقي: ','Estimated remaining scan: ')+progress.estimatedRemainingSeconds+'s':''))+'</span> <button type="button" class="search-stop-button" id="stopHyperionSearch">'+T('إيقاف البحث','Stop Search')+'</button>';
 const stop=$('stopHyperionSearch');if(stop)stop.onclick=async()=>{stop.disabled=true;stop.textContent=T('جارٍ الإيقاف…','Stopping…');await api('hyperionSearchStop').catch(()=>{})};
}
async function runHyperionSearchAsync(params){
 const started=await api('hyperionSearchStart',params);hyperionSearchRunning=true;lastHyperionSearchFingerprint=started.fingerprint;
 let status=null;
 while(true){
  status=await api('hyperionSearchStatus');
  if(status.searchId!==started.searchId)throw Error('Search was superseded by a newer request');
  if(status.status==='searching'||status.status==='stopping'){
   showHyperionSearchProgress(status);
   await new Promise(resolve=>setTimeout(resolve,650));
   continue;
  }
  break;
 }
 hyperionSearchRunning=false;
 $('msg').textContent=status.message||'';
 if(status.status==='failed')throw Error(status.error||'Hyperion search failed');
 const result=status.result||{};
 return {...result,rows:status.rows||[],count:(status.rows||[]).length,searchStatus:status.status,fingerprint:started.fingerprint};
}

async function executeSearchAndOpenPreview(){
 const runSerial=++hyperionSearchUiSerial;searchDiagnostics=null;
 if(!region){msg(T('حدد منطقة الدراسة أولًا.','Select an area first.'));return}
 if(!q.start||!q.end||q.start>q.end){msg(T('راجع تاريخ البداية والنهاية.','Check the start and end dates.'));return}
 busy=true;$('next').disabled=true;$('next').textContent=T('جارٍ البحث...','Searching...');
 msg(T('جارٍ البحث في كتالوج البيانات...','Searching the data catalog...'));
 try{
  let result;
  if(dataType==='hyperspectral'&&hyperSensor==='hyperion'){
   result=await runHyperionSearchAsync({area:region,start:q.start,end:q.end,limit:q.limit||50,levelPreference:hyperionLevelPreference,allIntersecting:hyperionAllIntersecting});
   if(runSerial!==hyperionSearchUiSerial)return;
   searchDiagnostics=result.diagnostics||null;
   rows=(result.rows||[]).map(x=>({id:x.id,entityId:x.entityId,displayId:x.displayId||x.id,date:x.date||'',score:x.score??null,coverage:x.coverage??null,cover:x.coverage??null,cloud:x.cloud??null,suggested:!!x.suggested,auto:!!x.suggested,hyper:true,hyperion:true,dataset:x.dataset,foot:x.foot||null,options:x.options||[],availableOptions:x.availableOptions||[],candidateOptions:x.candidateOptions||[],selectable:!!x.selectable,locationVerified:!!x.locationVerified,footprintSource:x.footprintSource||'',dateVerified:!!x.dateVerified,downloadable:!!x.downloadable,processingLevel:x.processingLevel||'',spatialResolution:x.spatialResolution||30,spectralChannels:x.spectralChannels||198,scoreWeight:x.scoreWeight,catalogBandRecordCount:x.catalogBandRecordCount,raw:x.raw||{}}));
   hyperionResultPage=0;hyperionFocusedId=null;hyperionProductChoices={};for(const r of rows){const best=r.availableOptions?.[0]||r.candidateOptions?.[0];if(best)hyperionProductChoices[r.id]=best.id}
   hyperionSearchMessage=result.diagnostics?.footprintVerification?.excludedUnverified&&!rows.length?T('لم يُعثر على مشاهد مؤكدة جغرافيًا في السجلات المفحوصة. تم استبعاد المشاهد مجهولة الحدود؛ راجع تقرير الفحص أو غيّر الفترة.','No geographically verified scenes in the scanned catalog records. Scenes with unknown footprints were excluded; export diagnostics or change the date range.'):result.searchStatus==='cancelled'?T('تم إيقاف البحث. النتائج الظاهرة جزئية وقد لا تتضمن كل المشاهد أو خيارات المنتجات.','Search stopped. Displayed results are partial and may not include all scenes or product options.'):result.diagnostics?.stoppedAtRequestedSceneTarget?T('تم العثور على العدد المطلوب من مجموعات الكتالوج؛ لم يتم مسح باقي الأرشيف. يتم التحقق من إتاحة التنزيل للمشاهد المختارة فقط.','Requested catalog scene target reached; the rest of the archive was not scanned. Download options will be checked for selected scenes only.'):result.diagnostics?.truncated?T('النتائج قد تكون جزئية بسبب حد النتائج أو توقف فحص الكتالوج أو غياب بعض الحدود. راجع تقرير الفحص.','Results may be partial: catalog scan incomplete, result limit reached, or some footprints unavailable. Review diagnostics.'):result.downloadPermission===false?T('تم الاتصال بـ USGS، لكن الحساب لا يملك صلاحية M2M Download. اطلب الصلاحية من ملف ERS قبل تنزيل المشاهد.','USGS is connected, but this account lacks M2M Download permission. Request it from the ERS profile before downloading scenes.'):result.optionsError?T('تعذر جلب خيارات تنزيل المنتجات من USGS. راجع صلاحيات M2M أو أعد الاختبار.','Could not retrieve USGS product download options. Check M2M permissions or test the connection again.'):result.rejectedNonHyperionScenes>0&&!rows.length?T('أعاد USGS سجلات غير خاصة بـ Hyperion (مثل ALI)، وتم استبعادها تلقائيًا. لم يُعثر بعد على مشاهد Hyperion مطابقة.','USGS returned non-Hyperion records (such as ALI); GeoSat excluded them. No matching Hyperion scenes were found yet.'):result.datasetAliasFallback?T('تم التحقق من مجموعة Hyperion باستخدام معرفها الرسمي رغم عدم ظهورها في الجرد العام.','The Hyperion collection was validated using its official alias although it was absent from the general inventory.'):result.message?T('الفترة المحددة لا تتداخل مع فترة تشغيل Hyperion (2001–2017).','The selected dates do not overlap the Hyperion mission period (2001–2017).'):'';ids=rows.filter(r=>r.auto&&!hyperionAllIntersecting).map(r=>r.id);hyperionDownloadPage=false;
  }else if(dataType==='hyperspectral'){
   result=await api('hyperspectralSearch',{area:region,start:q.start,end:q.end,limit:q.limit||50,product:hyperProduct});
   rows=(result.rows||[]).map((x,i)=>({id:x.id||x.title||('EMIT_'+i),date:x.start||'',score:x.review?.score??null,cover:x.review?.coverage??null,cloud:x.review?.cloud??null,need:['RFL','RFLUNCERT','MASK'],missing:x.review?.missing||[],flags:[],auto:!!x.review?.suggested,gsd:60,hyper:true,links:x.links||[],dataset:x.dataset||'EMITL2ARFL',review:x.review,foot:x.review?.footprint||null}));
   ids=rows.filter(r=>r.auto).map(r=>r.id);emitDownloadPage=false;
  }else{
   result=await api('search',{...q,area:region});
   searchDiagnostics=result.diagnostics||null;rows=result.rows||[];ids=rows.filter(r=>r.auto).map(r=>r.id);
  }
  if(runSerial!==hyperionSearchUiSerial)return;
  count=result.count??rows.length;searchCompleted=true;step=3;persistWizard();
 }catch(e){
  if(runSerial!==hyperionSearchUiSerial)return;
  searchCompleted=false;
  msg(dataType==='hyperspectral'&&hyperSensor==='hyperion'?(String(e?.message||e).includes('did not expose the EO-1 Hyperion')?T('تم الاتصال بـ USGS، لكن مجموعة بيانات EO-1 Hyperion غير ظاهرة ضمن مجموعات حسابك. تحقق من إتاحة المجموعة في كتالوج M2M.','USGS authentication succeeded, but the EO-1 Hyperion dataset is not exposed to this account. Check the collection in the M2M catalog.'):T('فشل بحث Hyperion عبر USGS. تحقق من حساب M2M والفترة الزمنية وصلاحيات مجموعة البيانات.','USGS Hyperion search failed. Check the M2M account, date range and dataset permissions.')):T('فشل البحث: ','Search failed: ')+(e?.message||String(e)));
  if(dataType==='hyperspectral'&&hyperSensor==='hyperion'){
   const detail=document.createElement('details'),summary=document.createElement('summary'),contents=document.createElement('small'),button=document.createElement('button');
   summary.textContent=T('تفاصيل USGS التقنية','USGS technical details');contents.textContent=String(e?.message||e);
   detail.append(summary,contents);button.type='button';button.textContent=T('إنشاء تقرير فحص تشخيصي','Generate diagnostic report');button.onclick=downloadHyperionDiagnostic;
   $('msg').append(detail,button);
  }
 }finally{
  busy=false;
  if(runSerial===hyperionSearchUiSerial){
   if(step===3){render();if(!rows.length)msg(noMatchingScenesMessage(searchDiagnostics))}
   else{$('next').disabled=false;$('next').textContent=T('بحث','Search')}
  }
 }
}

function hyperionReview(){
 const timing=searchDiagnostics?.timingsSeconds||{};
 const searchTimingHtml=Object.keys(timing).length?'<small class="search-timing">'+T('زمن البحث: ','Search timing: ')+T('الإجمالي ','total ')+Number(timing.total||0).toFixed(1)+'s · '+T('اكتشاف المنتجات ','product discovery ')+Number(timing.product_discovery||0).toFixed(1)+'s · '+T('صفحات الكتالوج ','catalog pages ')+Number(timing['scene-search']||0).toFixed(1)+'s</small>':'';
 const pct=v=>v==null?T('غير متاح','N/A'):(Number(v)>0&&Number(v)<0.01?'&lt;0.01%':Number(v).toFixed(2)+'%');
 const pageSize=100,pageCount=Math.max(1,Math.ceil(rows.length/pageSize));
 hyperionResultPage=Math.max(0,Math.min(pageCount-1,hyperionResultPage));
 const pageStart=hyperionResultPage*pageSize,visibleRows=rows.slice(pageStart,pageStart+pageSize);
 const catalogPending=rows.some(r=>(r.candidateOptions||[]).length>0);
 const reportButton='<button type="button" id="hyperionDiagnostic" class="wide">'+T('إنشاء تقرير فحص تشخيصي','Generate diagnostic report')+'</button>';
 $('card').innerHTML=head(T('معاينة وتنزيل Hyperion','Hyperion preview & download'),T('يتم تجميع ملفات الباندات التابعة للمشهد الواحد ومستوى المعالجة قبل عرضها.','Band files are grouped by acquisition and processing level before display.'))+
 '<div id="hyperionSelection" class="hyper-selection"></div>'+searchTimingHtml+(hyperionSearchMessage?'<div class="tip hyperion-search-notice">'+esc(hyperionSearchMessage)+'</div>':'')+
 '<div class="row hyper-buttons"><button id="hyperionSuggested">'+(catalogPending?T('اختيار المشاهد المرشحة','Select suggested scenes'):T('المشاهد المرشحة','Suggested'))+'</button><button id="hyperionSelectAll">'+T('تحديد الكل','Select all')+'</button><button id="hyperionClear">'+T('إلغاء التحديد','Clear')+'</button></div>'+
 reportButton+
 (rows.some(r=>r.foot)?'<div class="hyperion-map-legend"><span><i style="background:#d28c38"></i>'+T('متاح','Available')+'</span><span><i style="background:#0085ff"></i>'+T('محدد للتنزيل','Selected')+'</span><span><i style="background:#ff3030"></i>'+T('معروض حاليًا','Focused')+'</span></div>':'')+
 (pageCount>1?'<div class="row hyper-buttons"><button type="button" id="hyperionPrevPage" '+(hyperionResultPage===0?'disabled':'')+'>'+T('السابق','Previous')+'</button><small>'+T('عرض','Showing')+' '+(pageStart+1)+'–'+(pageStart+visibleRows.length)+' / '+rows.length+'</small><button type="button" id="hyperionNextPage" '+(hyperionResultPage===pageCount-1?'disabled':'')+'>'+T('التالي','Next')+'</button></div>':'')+
 (rows.length?'<div class="hyper-scene-list">'+visibleRows.map((r,localIndex)=>{
  const i=pageStart+localIndex;
  const opts=(r.options||[]).filter(o=>o.spectral),avail=[...(r.availableOptions||[]),...(r.candidateOptions||[])],selected=hyperionProductChoices[r.id]||'';
  const selectedOpt=opts.find(o=>String(o.id)===String(selected));
  const size=selectedOpt?.sizeBytes;
  const eta=null;
  const availableBands=selectedOpt?.availableBandCount??0;
  const catalogBands=selectedOpt?.catalogBandCount??0;
  const calibrated=selectedOpt?.calibratedAvailableBandCount??0;
  const expected=selectedOpt?.expectedCalibratedBandCount??198;
  const missing=(selectedOpt?.missingCalibratedAvailableBands||[]).slice(0,18);
  const productIds=(selectedOpt?.optionIds||[]).slice(0,4);
  const groupLabels=(selectedOpt?.fileGroups||[]).map(g=>typeof g==='string'?g:(g?.groupName||g?.name||g?.id||'')).filter(Boolean).slice(0,4);
  const levelLabel=opt=>String(opt.processingLevel||opt.id||'').toUpperCase()==='ALL'?T('كل المنتجات المتاحة','All available products'):String(opt.processingLevel||opt.id||'').toUpperCase()==='AUTO'?T('أي منتج متاح (موصى به)','Any available product (recommended)'):String(opt.processingLevel||opt.id||'').toUpperCase();
  return '<article class="scene hyper-scene hyperion-scene'+(r.id===hyperionFocusedId?' focused-hyperion-scene':'')+'" id="hyperionScene'+i+'" data-hyperion-card="'+i+'"><label class="hyper-scene-head"><input type="checkbox" data-hyperion-scene="'+i+'" '+(ids.includes(r.id)?'checked':'')+'><span dir="ltr">'+esc((r.date||'—').slice(0,10))+'</span>'+(r.suggested?'<span class="pill">'+T('مرشّح','Suggested')+'</span>':'')+'<strong class="hyper-score">'+(r.score==null?T('غير متاح','N/A'):r.score+'/100')+'</strong></label>'+
  '<small class="hyper-id" dir="ltr">'+esc(r.displayId||r.id)+'</small><div class="hyper-metrics"><span>'+T('التغطية','Coverage')+' <strong>'+pct(r.coverage)+'</strong></span><span>'+T('السحب','Cloud')+' <strong>'+pct(r.cloud)+'</strong></span></div>'+
  '<small dir="ltr">EO-1 Hyperion · 30 m · B008–B057 · B077–B224</small><small>'+T('198 قناة معايرة متوقعة (50 VNIR و148 SWIR)','198 expected calibrated channels (50 VNIR and 148 SWIR)')+'</small>'+
  '<label>'+T('مستوى المعالجة / مجموعة الباندات','Processing level / band set')+'</label><select class="hyperion-product-choice" data-hyperion-product="'+i+'">'+(opts.length?opts.map(o=>{
    const level=levelLabel(o),ac=Number(o.availableBandCount||0),cc=Number(o.calibratedAvailableBandCount||0),ec=Number(o.expectedCalibratedBandCount||198);
    const isUnavailable=(!o.available&&!o.pendingVerification)||!o.spectral||(!['auto','all'].includes(hyperionLevelPreference)&&String(o.processingLevel||o.id||'').toLowerCase()!==hyperionLevelPreference);
    const duplicateName=opts.filter(x=>String(x.productName||'').trim().toLowerCase()===String(o.productName||'').trim().toLowerCase()).length>1;
    const identity=o.apiId||o.id;
    const disambiguator=duplicateName?' · '+T('معرف','ID')+' '+identity+(o.downloadSystem?' · '+o.downloadSystem:''):'';
    const label=o.pendingVerification
      ? `${level} · ${o.bandItems?.length?Number(o.calibratedCatalogBandCount||0)+'/'+ec+' '+T('معايرة في الكتالوج','calibrated in catalog'):T('منتجات المشهد','scene products')} · ${T('بانتظار فحص التنزيل','download check pending')}`
      : o.bandItems?.length ? `${level} · ${ac}/${Number(o.catalogBandCount||0)} ${T('ملف باند متاح','band files available')} · ${cc}/${ec} ${T('قناة معايرة','calibrated')}${disambiguator}`
      : `${level} · ${o.productName||''}${disambiguator}`;
    return '<option value="'+esc(o.id)+'" '+(String(o.id)===String(selected)?'selected':'')+' '+(isUnavailable?'disabled':'')+'>'+esc(label)+(o.available||o.pendingVerification?'':' · '+T('غير متاح','Unavailable'))+'</option>';
  }).join(''):'<option value="">'+T('لا يوجد مستوى معالجة قابل للتنزيل','No downloadable processing level')+'</option>')+'</select>'+(selectedOpt&&!selectedOpt.pendingVerification?'<small>'+T('معرف منتج USGS: ','USGS Product ID: ')+esc(selectedOpt.apiId||selectedOpt.id||'—')+(selectedOpt.downloadSystem?' · '+T('نظام التنزيل: ','Download system: ')+esc(selectedOpt.downloadSystem):'')+(productIds.length?' · '+T('معرفات الخيارات: ','Option IDs: ')+esc(productIds.join(', '))+((selectedOpt.optionIds||[]).length>4?' …':''):'')+(groupLabels.length?' · '+T('مجموعات الملفات: ','File groups: ')+esc(groupLabels.join(', ')):'')+'</small>':'')+
  '<div class="hyper-assets">'+(avail.length?avail.map(o=>'<span class="asset-chip listed">'+esc(levelLabel(o))+' · '+(o.pendingVerification?(o.publicScenePlan?T('بانتظار فحص المنتج','product check pending'):Number(o.calibratedCatalogBandCount||0)+'/198 '+T('معايرة في الكتالوج','calibrated in catalog')):Number(o.availableBandCount||0)+' '+T('باند متاح','bands available'))+'</span>').join(''):'<span class="asset-chip missing">'+T('لا توجد ملفات باند متاحة للتنزيل','No downloadable band files available')+'</span>')+'</div>'+
  (selectedOpt?.pendingVerification?'<small>'+T('عدد القنوات المعايرة في الكتالوج: ','Calibrated channels in catalog: ')+(selectedOpt.publicScenePlan?'N/A':Number(selectedOpt.calibratedCatalogBandCount||0)+'/198')+' · '+T('الإتاحة للتنزيل: لم تُفحص بعد.','Download availability: not checked yet.')+'</small>':selectedOpt?.bandItems?.length?'<small>'+T('ملفات الباند في الكتالوج: ','Band files in catalog: ')+catalogBands+' · '+T('القابلة للتنزيل: ','Downloadable: ')+availableBands+' · '+T('القنوات المعايرة المتاحة: ','Calibrated channels available: ')+calibrated+'/'+expected+'</small>'+
   (missing.length?'<small class="alert">'+T('قنوات معايرة غير متاحة حاليًا: ','Calibrated channels currently missing: ')+missing.map(n=>'B'+String(n).padStart(3,'0')).join(', ')+(missing.length>=18?' …':'')+'</small>':'')+
   '<small>'+T('حجم الملفات المتاح جمعه من خيارات USGS: ','Aggregate size reported by USGS: ')+(size?(size/1024/1024).toFixed(2)+' MiB':'—')+(eta?' · ~ '+eta+' '+T('دقيقة','min'):'')+'</small>'
   :'<small>'+T('خيارات التنزيل التي أعادها USGS: ','USGS download options: ')+avail.length+'</small>')+
  (r.locationVerified&&r.footprintSource?'<small>'+T('مصدر الحدود: ','Footprint source: ')+esc(r.footprintSource)+'</small>':'')+(!r.locationVerified?'<small class="alert">'+T('حدود المشهد غير متاحة؛ التداخل المكاني لم يُتحقق منه.','Scene footprint unavailable; AOI overlap is unverified.')+'</small>':'')+(!r.dateVerified?'<small class="alert">'+T('تاريخ التصوير غير مؤكد.','Acquisition date is unverified.')+'</small>':'')+
  '<small>'+T('تُعرض كل عملية تصوير مرة واحدة؛ مستويات L1T وL1GST منفصلة داخل القائمة.','Each acquisition is displayed once; L1T and L1GST are separate choices within the list.')+'</small>'+
  '<button type="button" class="hyper-foot-button" data-hyperion-foot="'+i+'" '+(!r.foot?'disabled':'')+'>'+T('عرض حدود المشهد','Show scene footprint')+'</button></article>';
 }).join('')+'</div>':'<p>'+T('لا توجد مشاهد مطابقة. راجع الفترة الزمنية أو صلاحيات مجموعة بيانات Hyperion في USGS.','No matching scenes. Check the date range or your USGS access to the Hyperion dataset.')+'</p>')+
 '<div id="hyperionAdvice"></div><details><summary>'+T('كيف تم تقييم المشاهد؟','How are scenes ranked?')+'</summary><p>'+T('يتم تجميع ملفات الباندات حسب معرف المشهد ومستوى المعالجة. عدد القنوات المعايرة المتاحة يُقارن بالعدد المتوقع 198؛ ولا تعني سلامة ملف منفرد اكتمال المشهد.','Band files are grouped by scene ID and processing level. Available calibrated channels are compared with the expected 198; integrity of one file does not mean the scene is complete.')+'</p></details><details><summary>'+T('تفاصيل المستشعر والباندات','Sensor & band details')+'</summary>'+hyperspectralBandInfo()+'</details>'+
 '<div class="emit-download-panel"><h3>'+T('تنزيل مجموعة باندات Hyperion','Download Hyperion band set')+'</h3><p>'+T('سيطلب GeoSat جميع ملفات الباندات المتاحة للمشهد ومستوى المعالجة المختار، ثم يقارن الملفات المطلوبة والمستلمة والقنوات المعايرة قبل إعلان الاكتمال.','GeoSat requests all available band files for the selected scene and processing level, then compares requested, received and calibrated channels before reporting completion.')+'</p>'+(hyperionMetadataOnly?'<small>'+T('وضع البيانات الوصفية فقط مفعّل. ألغِه من صفحة Data لتمكين التنزيل.','Metadata-only mode is enabled. Turn it off on the Data page to enable downloads.')+'</small>':'')+'</div>';
 const choose=predicate=>{hyperionFocusedId=null;ids=rows.filter(predicate).map(r=>r.id);$('card').querySelectorAll('[data-hyperion-scene]').forEach(el=>el.checked=ids.includes(rows[+el.dataset.hyperionScene].id));updateHyperionSelection();persistWizard()};
 $('hyperionSuggested').onclick=()=>choose(r=>catalogPending?(r.locationVerified&&r.dateVerified&&(r.candidateOptions||[]).some(o=>String(o.id)===String(hyperionProductChoices[r.id])&&(o.publicScenePlan?r.suggested:Number(o.calibratedCatalogBandCount||0)===198))):r.suggested&&r.downloadable);
 $('hyperionSelectAll').onclick=()=>choose(r=>r.selectable||r.downloadable);
 $('hyperionClear').onclick=()=>choose(()=>false);
 $('card').querySelectorAll('[data-hyperion-scene]').forEach(el=>el.onchange=()=>{const id=rows[+el.dataset.hyperionScene].id;if(hyperionFocusedId===id)hyperionFocusedId=null;if(el.checked){if(!ids.includes(id))ids.push(id)}else ids=ids.filter(x=>x!==id);updateHyperionSelection();persistWizard()});
 $('card').querySelectorAll('[data-hyperion-product]').forEach(el=>el.onchange=()=>{const row=rows[+el.dataset.hyperionProduct];const opt=row.options.find(o=>String(o.id)===el.value);if(opt&&(opt.available||opt.pendingVerification)&&opt.spectral&&(['auto','all'].includes(hyperionLevelPreference)||String(opt.processingLevel||opt.id).toLowerCase()===hyperionLevelPreference))hyperionProductChoices[row.id]=opt.id;else delete hyperionProductChoices[row.id];updateHyperionSelection();persistWizard()});
 $('card').querySelectorAll('[data-hyperion-foot]').forEach(el=>el.onclick=()=>{const r=rows[+el.dataset.hyperionFoot];if(!r.foot)return;setHyperionFocus(r.id);map.fitBounds(L.geoJSON(r.foot).getBounds(),{padding:[35,35],maxZoom:14})});
 $('card').querySelectorAll('[data-hyperion-card]').forEach(el=>el.onclick=e=>{
  if(e.target.closest('button,input,select,label,option,a'))return;
  const r=rows[+el.dataset.hyperionCard];if(r?.foot)setHyperionFocus(r.id);
 });
 $('hyperionDiagnostic').onclick=downloadHyperionDiagnostic;
 if($('hyperionPrevPage'))$('hyperionPrevPage').onclick=()=>{hyperionResultPage--;hyperionReview()};
 if($('hyperionNextPage'))$('hyperionNextPage').onclick=()=>{hyperionResultPage++;hyperionReview()};
 updateHyperionSelection();
}
function updateHyperionSelection(){
 const el=$('hyperionSelection');if(!el)return;
 const chosen=rows.filter(r=>ids.includes(r.id));
 const valid=chosen.filter(r=>(r.options||[]).some(o=>(o.available||o.pendingVerification)&&o.spectral&&String(o.id)===String(hyperionProductChoices[r.id])&&(['auto','all'].includes(hyperionLevelPreference)||String(o.processingLevel||o.id).toLowerCase()===hyperionLevelPreference)));
 const selectedBands=chosen.reduce((sum,r)=>{const o=(r.options||[]).find(x=>String(x.id)===String(hyperionProductChoices[r.id]));return sum+Number(o?.availableBandCount||0)},0);
 const selectedCalibrated=chosen.reduce((sum,r)=>{const o=(r.options||[]).find(x=>String(x.id)===String(hyperionProductChoices[r.id]));return sum+Number(o?.calibratedAvailableBandCount||0)},0);
 const pendingCount=valid.filter(r=>(r.options||[]).some(o=>o.pendingVerification&&String(o.id)===String(hyperionProductChoices[r.id]))).length;
 el.textContent=T('المشاهد المحددة: ','Selected scenes: ')+chosen.length+' / '+rows.length+' · '+T('مجموعات بانتظار الفحص: ','Band sets pending verification: ')+pendingCount+' · '+T('مجموعات تم فحص الإتاحة: ','Band sets with availability checked: ')+(valid.length-pendingCount)+(valid.length>pendingCount?' · '+T('ملفات الباند المتاحة: ','Available band files: ')+selectedBands+' · '+T('القنوات المعايرة: ','Calibrated channels: ')+selectedCalibrated+'/'+(198*(valid.length-pendingCount)):'');
 $('hyperionAdvice').innerHTML=tip(!rows.length?T('جرّب فترة تاريخية ضمن 2001–2017.','Try a historical date range within 2001–2017.'):!chosen.length?T('اختر مشهدًا ومستوى معالجة من الكتالوج؛ يتم فحص الإتاحة عند بدء التنزيل.','Select a catalog acquisition and level; availability is checked when downloading.'):valid.length!==chosen.length?T('بعض المشاهد المحددة لا تملك مجموعة باندات متاحة بمستوى المعالجة المختار. اختر مستوى متاحًا أو غيّر التفضيل إلى Any.','Some selected scenes have no available band set at the chosen processing level. Select an available level or switch preference to Any.'):T('سيفحص GeoSat خيارات التنزيل للمشاهد المحددة أولًا، ثم يطلب الملفات المتاحة ويتحقق من اكتمال القنوات.','GeoSat first checks download options for selected acquisitions, then downloads available files and verifies channel completeness.'))+'<small>'+T('يتم الفصل بين سلامة كل ملف واكتمال مجموعة القنوات؛ إذا غابت قناة معايرة فستكون النتيجة PARTIAL.','Individual file integrity is distinct from band-set completeness; missing calibrated channels result in PARTIAL status.')+'</small>';
 $('next').disabled=!valid.length||valid.length!==chosen.length||hyperionMetadataOnly||busy;
 $('card').querySelectorAll('[data-hyperion-card]').forEach(el=>el.classList.toggle('focused-hyperion-scene',rows[+el.dataset.hyperionCard]?.id===hyperionFocusedId));
 if(typeof drawHyperFootprints==='function')drawHyperFootprints();
}


async function downloadHyperionDiagnostic(){
 try{
  const result=await api('hyperionDiagnosticReport',{});
  const blob=new Blob([result.content||''],{type:'text/plain;charset=utf-8'});
  const url=URL.createObjectURL(blob),a=document.createElement('a');
  a.href=url;a.download=result.filename||'GeoSat_Diagnostic_Report.txt';
  document.body.appendChild(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1500);
 }catch(e){msg(T('تعذر إنشاء تقرير الفحص: ','Could not create diagnostic report: ')+(e?.message||String(e)))}
}

function hyperionDownloadProgressPage(){
 $('card').innerHTML=head(T('تنزيل Hyperion','Hyperion download'),T('متابعة تجهيز ملفات الباندات من USGS والتحقق من سلامة الملفات واكتمال القنوات.','Track USGS band-file preparation, file integrity and calibrated-channel completeness.'))+
 '<div class="emit-download-panel"><h3>'+T('حالة التنزيل','Download status')+'</h3><div id="hyperionDownloadStatus" role="status" aria-live="polite"></div><div id="hyperionDownloadFiles"></div></div>';
 api('hyperionDownloadStatus').then(s=>{drawHyperionDownloadState(s);if(s.status==='downloading')pollHyperionDownload()}).catch(e=>{$('hyperionDownloadStatus').textContent=T('تعذر قراءة حالة تنزيل Hyperion. تحقق من الاتصال وأعد فتح الصفحة.','Could not read Hyperion download status. Check connectivity and reopen the page.')});
}
function drawHyperionDownloadState(s){
 const status=$('hyperionDownloadStatus'),files=$('hyperionDownloadFiles');if(!status||!files)return;
 const pct=s.progress||0, speed=((s.speed_bps||0)/1024/1024).toFixed(2), done=((s.downloaded_bytes||0)/1024/1024).toFixed(1),total=((s.download_total_bytes||0)/1024/1024).toFixed(1);
 const eta=s.eta_seconds==null?'—':s.eta_seconds>=60?Math.floor(s.eta_seconds/60)+'m '+(s.eta_seconds%60)+'s':s.eta_seconds+'s';
 const labels={downloading:T('جارٍ تجهيز ملفات الباند وتنزيلها','Preparing and downloading band files'),complete:T('اكتملت مجموعة القنوات المعايرة والتحقق من الملفات','Calibrated band set complete; files verified'),partial:T('انتهى التنزيل لكن مجموعة Hyperion غير مكتملة','Download finished, but the Hyperion band set is partial'),failed:T('فشل التنزيل','Download failed'),cancelled:T('تم إيقاف التنزيل؛ يمكن إعادة المحاولة','Download stopped; you can retry')};
 const productCheck=s.productVerification||{};
 const calibrated=Number(s.downloadedCalibratedBandCount||0),expectedCalibrated=Number(s.expectedCalibratedBandCount||198);
 status.innerHTML='<p class="'+(s.status==='complete'?'success':s.status==='partial'||s.status==='failed'?'alert':'')+'">'+esc(s.status==='downloading'&&s.phase==='product_verification'?T('جارٍ فحص خيارات USGS للمشاهد المحددة','Verifying USGS options for selected acquisitions'):labels[s.status]||s.message||'')+'</p><progress max="100" value="'+pct+'"></progress><small>'+pct+'% · '+(s.completed_files||0)+' / '+(s.total_files||0)+' '+T('ملفًا تم تنزيله','files downloaded')+'</small>'+
 (s.phase==='product_verification'&&productCheck.batchesTotal?'<p>'+T('طلبات فحص المنتجات المكتملة: ','Product verification requests completed: ')+(productCheck.batchesCompleted||0)+'</p>':'')+
 (Array.isArray(productCheck.scenes)&&productCheck.scenes.length?'<div>'+productCheck.scenes.map(v=>'<small dir="ltr">'+esc(v.sceneId)+' · '+esc(v.processingLevel)+' · '+(v.archiveContentsUnverified?T('منتج كامل؛ ستُفحص القنوات بعد استخراج الأرشيف','Full product; channels checked after archive extraction'):v.availabilityUnverifiedUntilGroupRequest?T('مسار مجموعة الملفات: الإتاحة بانتظار الاستجابة','File group route: availability pending'):v.availabilityUnknown?T('تعذر التحقق من الإتاحة بسبب خطأ USGS','Availability unknown: USGS request error'):v.archiveContentsUnverified?T('محتويات الأرشيف لم تُفحص بعد','Archive contents not yet verified'):T('ملفات الكتالوج: ','Catalog files: ')+Number(v.catalogBandCount||0)+' · '+T('المعايرة المتاحة للتنزيل: ','Calibrated available: ')+Number(v.calibratedAvailableBandCount||0)+'/'+Number(v.expectedCalibratedBandCount||198))+'</small>').join('')+'</div>':'')+
 (s.expectedCalibratedBandCount!=null?'<p><b>'+T('القنوات المعايرة التي تم تنزيلها: ','Calibrated channels downloaded: ')+calibrated+' / '+expectedCalibrated+'</b></p>':'')+
 (s.status==='downloading'?'<p>'+T('السرعة','Speed')+': <b>'+speed+' MiB/s</b> · ETA: <b>'+eta+'</b></p><small>'+done+' / '+total+' MiB '+T('تم تنزيلها','downloaded')+'</small>':'')+
 (s.levelBatchTotal?'<small>'+T('مستوى المعالجة','Processing level')+' '+s.levelBatch+' / '+s.levelBatchTotal+' · '+esc(s.currentProcessingLevel||'')+'</small>':'')+
 (Array.isArray(s.levelOutcomes)?'<div>'+s.levelOutcomes.map(v=>'<small dir="ltr">'+esc(v.sceneId)+' · '+esc(v.level)+' · '+esc(({complete:T('مكتمل','Complete'),partial:T('جزئي','Partial'),failed:T('فشل','Failed'),unverified:T('غير متحقق','Unverified')})[v.status]||v.status)+'</small>').join('')+'</div>':'')+
 (s.current_file?'<p dir="ltr">'+esc(s.current_file)+'</p>':'')+
 (s.status==='downloading'?'<button id="stopHyperionDownload">'+T('إيقاف التنزيل','Stop download')+'</button>':'')+
 '<button type="button" id="hyperionDiagnosticFromProgress">'+T('إنشاء تقرير فحص تشخيصي','Generate diagnostic report')+'</button>'+
 (s.status==='partial'?'<p class="alert">'+T('سلامة الملفات التي تم تنزيلها لا تعني اكتمال المشهد. راجع قائمة القنوات الناقصة وتقرير الفحص.','Integrity of downloaded files does not mean the scene is complete. Review missing channels and the diagnostic report.')+'</p>':'')+
 (s.status==='failed'?'<p class="alert">'+T('فشل تنزيل منتجات Hyperion. راجع تفاصيل الخطأ أدناه.','Hyperion download failed. Review the technical details below.')+'</p><details><summary>'+T('تفاصيل تقنية من USGS','USGS technical details')+'</summary><p dir="ltr">'+esc(s.message||'')+'</p></details>':'');
 if(Array.isArray(s.files))files.innerHTML=s.files.map(f=>'<article class="hyperion-file-row"><b dir="ltr">'+esc(f.entityId||'')+' · '+esc(f.filename)+'</b><small>'+(Number(f.size||0)/1024/1024).toFixed(3)+' MiB · SHA-256 '+esc((f.sha256||'').slice(0,20))+'… · '+esc(f.status)+(f.bandNumber?' · B'+String(f.bandNumber).padStart(3,'0'):'')+(f.band_file_count?' · '+T('باندات مستخرجة: ','Band files: ')+f.band_file_count:'')+'</small></article>').join('');
 if(s.band_file_count)files.insertAdjacentHTML('beforeend','<p>'+T('ملفات الباندات المستخرجة والمسمّاة: ','Extracted and named band files: ')+s.band_file_count+'</p>');
 if(Array.isArray(s.groupReports)&&s.groupReports.length){
  files.insertAdjacentHTML('beforeend','<h4>'+T('فحص اكتمال المشهد','Scene completeness inspection')+'</h4>'+s.groupReports.map(g=>{
   const missing=(g.missingCalibratedDownloadedBands||[]);
   return '<article class="hyperion-file-row"><b dir="ltr">'+esc(g.sceneId)+' · '+esc(g.processingLevel)+'</b><small>'+T('القنوات المعايرة: ','Calibrated channels: ')+g.calibratedDownloadedCount+'/'+g.expectedCalibratedBandCount+' · '+T('ملفات الكتالوج: ','Catalog files: ')+g.catalogBandCount+' · '+T('الملفات المتاحة: ','Available files: ')+g.availableBandCount+' · '+T('الملفات المنزلة: ','Downloaded files: ')+g.downloadedFileCount+'/'+g.requestedBandCount+'</small>'+
    (missing.length?'<small class="alert">'+T('قنوات معايرة ناقصة: ','Missing calibrated bands: ')+missing.slice(0,80).map(n=>'B'+String(n).padStart(3,'0')).join(', ')+(missing.length>80?' …':'')+'</small>':'<small class="success">'+T('كل القنوات المعايرة المتوقعة موجودة.','All expected calibrated channels are present.')+'</small>')+'</article>';
  }).join(''));
 }
 if(s.quality_report)files.insertAdjacentHTML('beforeend','<p class="success">'+T('تقرير جودة الباندات: ','Spectral quality report: ')+'<span dir="ltr">'+esc(s.quality_report)+'</span></p>');
 if(Array.isArray(s.processing_warnings)&&s.processing_warnings.length)files.insertAdjacentHTML('beforeend','<div class="tip">'+T('ملاحظات المعالجة: ','Processing notes: ')+'<br>'+s.processing_warnings.map(esc).join('<br>')+'</div>');
 if(s.status==='complete'||s.status==='partial')files.insertAdjacentHTML('beforeend','<p class="'+(s.status==='complete'?'success':'alert')+'">'+(s.status==='complete'?T('تم التحقق من جميع القنوات المعايرة المطلوبة.','All requested calibrated channels were verified.'):T('تم الاحتفاظ بالملفات التي تم تنزيلها، لكن لم تكتمل كل القنوات المعايرة المطلوبة.','Downloaded files were preserved, but not all expected calibrated channels were obtained.'))+'</p><button id="openHyperionFolder">'+T('فتح مجلد التنزيل','Open download folder')+'</button>');
 if(s.status==='complete'||s.status==='partial'){
  if($('openHyperionFolder'))$('openHyperionFolder').onclick=async()=>{try{await api('hyperionOpenFolder',{path:s.output_folder})}catch(e){msg(T('تعذر فتح مجلد التنزيل.','Could not open the download folder.'))}};
 }
 if($('hyperionDiagnosticFromProgress'))$('hyperionDiagnosticFromProgress').onclick=downloadHyperionDiagnostic;
 if(s.status==='downloading'&&$('stopHyperionDownload'))$('stopHyperionDownload').onclick=async()=>{await api('hyperionDownloadStop');$('stopHyperionDownload').disabled=true};
 const next=$('next');if(next&&step===3&&dataType==='hyperspectral'&&hyperSensor==='hyperion'){
  next.disabled=s.status==='downloading';next.textContent=s.status==='downloading'?T('جارٍ التنزيل...','Downloading...'):s.status==='complete'?T('العودة للمعاينة','Back to preview'):T('إعادة المحاولة / استكمال','Retry / resume');
 }
}

async function pollHyperionDownload(){
 try{const s=await api('hyperionDownloadStatus');drawHyperionDownloadState(s);if(s.status==='downloading')window.hyperionPollTimer=setTimeout(pollHyperionDownload,1200)}
 catch(e){if($('hyperionDownloadStatus'))$('hyperionDownloadStatus').textContent=T('تعذر تحديث حالة تنزيل Hyperion. تحقق من الاتصال وأعد المحاولة.','Could not refresh Hyperion download status. Check the connection and retry.')}
}
function hyperReview(){
 if(hyperSensor==='hyperion')return hyperionReview();
 const required=['RFL','RFLUNCERT','MASK'];
 const pct=v=>v==null?T('غير متاح','N/A'):Number(v.toFixed(2)).toString()+'%';
 $('card').innerHTML=head(T('معاينة وتنزيل البيانات فائقة الأطياف','Hyperspectral preview & download'),T('التقييم مبني على الكتالوج. جودة البكسلات وسلامة الملفات الكاملة تحتاجان إلى التحقق بعد التنزيل.','Ranking is catalog-based. Pixel quality and full file integrity require verification after download.'))+
 '<div id="hyperSelection" class="hyper-selection"></div>'+
 '<div class="row hyper-buttons"><button id="emitSuggested">'+T('المشاهد المرشحة','Suggested')+'</button><button id="emitSelectAll">'+T('تحديد الكل','Select all')+'</button><button id="emitClear">'+T('إلغاء التحديد','Clear')+'</button></div>'+
 '<details class="hyper-check-settings"><summary>'+T('فحص الروابط والحجم','Link & size checks')+'</summary><label for="hyperCheckMode">'+T('طريقة الفحص','Check mode')+'</label><select id="hyperCheckMode"><option value="online">'+T('فحص روابط الملفات (أونلاين)','Online product link checks')+'</option><option value="catalog">'+T('الكتالوج فقط','Catalog only')+'</option></select><button id="hyperRecheck" class="wide">'+T('إعادة فحص الروابط','Recheck links')+'</button><small>'+T('يفحص البرنامج روابط الملفات وأحجامها المعلنة دون حفظ الصور.','Checks product links and reported sizes without saving imagery.')+'</small></details>'+
 (rows.length?'<div class="hyper-scene-list">'+rows.map((r,i)=>{
   const v=r.review||{},available=v.files||[],derived=available.filter(f=>f.derived).length;
   return '<div class="scene hyper-scene" id="hyperScene'+i+'"><label class="hyper-scene-head"><input type="checkbox" data-emit-scene="'+i+'" '+(ids.includes(r.id)?'checked':'')+'><span dir="ltr">'+esc((r.date||'—').slice(0,10))+'</span>'+(r.auto?'<span class="pill">'+T('مرشّح','Suggested')+'</span>':'')+'<strong class="hyper-score" title="'+T('عوامل معلومة من أصل 100 نقطة: ','Known factor weights out of 100: ')+esc(v.score_weight??'—')+'">'+(r.score==null?T('غير متاح','N/A'):r.score+'/100')+'</strong></label>'+
   '<small class="hyper-id" dir="ltr">'+esc(r.id)+'</small><div class="hyper-metrics"><span>'+T('التغطية','Coverage')+' <strong>'+pct(r.cover)+'</strong></span><span>'+T('السحب','Cloud')+' <strong>'+pct(r.cloud)+'</strong></span></div>'+
   '<small dir="ltr">EMIT L2A · 285 '+T('قناة','bands')+' · 381–2493 nm · ~7.5 nm · 60 m</small>'+
   '<div class="hyper-assets">'+required.map(kind=>{const f=available.find(f=>f.type===kind);return '<span class="asset-chip '+(!f?'missing':f.derived?'derived':'listed')+'" title="'+(!f?T('رابط مفقود','Missing link'):f.derived?T('رابط متوقع من اسم المنتج؛ غير مؤكد أونلاين','Expected link from product naming; not verified online'):T('رابط مدرج في الكتالوج','Catalog-listed link'))+'">'+(f?'':'— ')+kind+(f?.derived?'*':'')+'</span>'}).join('')+'<span>'+available.length+'/3 '+T('روابط متوقعة','expected links')+'</span></div>'+
   (derived?'<small>'+T('* رابط مشتق من نمط تسمية المنتج، يحتاج تحققًا.','* Link inferred from product naming; needs verification.')+'</small>':'')+
   '<div class="hyper-estimate" id="hyperEst'+i+'" role="status"></div>'+
   '<button type="button" class="hyper-foot-button" data-foot="'+i+'" '+(!r.foot?'disabled':'')+'>'+T('عرض حدود المشهد','Show scene footprint')+'</button></div>';
  }).join('')+'</div>':'<p>'+T('لا توجد نتائج. ارجع إلى البيانات وعدّل الفترة الزمنية.','No results. Return to Data and adjust the date range.')+'</p>')+
 '<div id="hyperAdvice"></div><details><summary>'+T('كيف تم التقييم؟','How are scenes ranked?')+'</summary><p>'+T('التغطية 50 نقطة، روابط ملفات المنتج المتوقعة 25، السحب إذا أفصح الكتالوج عنها 15، وحداثة التصوير داخل الفترة المختارة 10. تُستبعد العوامل المجهولة ويعاد حساب الدرجة من 100 حسب الأوزان المعروفة. العلامة «مرشّح» تشير إلى أفضل مشهد يتقاطع مع منطقة الدراسة وله روابط متوقعة للملفات الثلاثة؛ لا تضمن الجودة أو اكتمال التغطية. التغطية تقريبية هندسيًا من حدود الكتالوج وليست نسبة البكسلات الصالحة.','Coverage 50 points, expected product links 25, catalog cloud when reported 15, and recency within your chosen dates 10. Unknown factors are excluded and the score is normalized to 100 using known weights. Suggested marks the best scene with known AOI overlap and expected links for all three files; not a quality or full-coverage guarantee. Coverage is an approximate geometric intersection, not valid-pixel coverage.')+'</p></details>'+
 '<details><summary>'+T('تفاصيل الباندات والمنتج','Band & product details')+'</summary>'+hyperspectralBandInfo()+'</details>'+
 '<div class="emit-download-panel"><h3>'+T('منتجات EMIT','EMIT products')+'</h3><p>'+T('سيتم تنزيل ملفات RFL وRFLUNCERT وMASK معًا لكل مشهد محدد.','RFL, RFLUNCERT and MASK will be downloaded together for each selected scene.')+'</p>'+(hyperMetadataOnly?'<small>'+T('وضع البيانات الوصفية فقط مفعّل؛ ألغِه من صفحة البيانات لتمكين تنزيل الملفات.','Metadata-only mode is enabled; turn it off on the Data page to enable product downloads.')+'</small>':'')+'</div>';
 function choose(predicate){ids=rows.filter(predicate).map(r=>r.id);$('card').querySelectorAll('[data-emit-scene]').forEach(el=>el.checked=ids.includes(rows[+el.dataset.emitScene].id));updateHyperSelection();persistWizard()}
 $('emitSuggested').onclick=()=>choose(r=>r.auto);
 $('emitSelectAll').onclick=()=>choose(()=>true);
 $('emitClear').onclick=()=>choose(()=>false);
 $('card').querySelectorAll('[data-emit-scene]').forEach(el=>el.onchange=()=>{const id=rows[+el.dataset.emitScene].id;if(el.checked){if(!ids.includes(id))ids.push(id)}else ids=ids.filter(x=>x!==id);updateHyperSelection();persistWizard()});
 $('card').querySelectorAll('[data-foot]').forEach(el=>el.onclick=()=>{
  const r=rows[+el.dataset.foot];if(!r.foot)return;
  drawHyperFootprints(r);map.fitBounds(L.geoJSON(r.foot).getBounds(),{padding:[35,35],maxZoom:14});
 });
 $('hyperCheckMode').value=hyperCheckMode;
 $('hyperCheckMode').onchange=()=>{hyperCheckMode=$('hyperCheckMode').value;persistWizard();checkHyperLinks()};
 $('hyperRecheck').onclick=()=>{rows.forEach(r=>delete r.preflight);checkHyperLinks()};
 updateHyperSelection();checkHyperLinks();
}
function hyperionFootprintContains(geom,lng,lat){
 const ringContains=ring=>{let inside=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const [x,y]=ring[i],[u,v]=ring[j];if((y>lat)!==(v>lat)&&lng<(u-x)*(lat-y)/(v-y)+x)inside=!inside;
 }return inside};
 if(!geom)return false;
 if(geom.type==='Feature')return hyperionFootprintContains(geom.geometry,lng,lat);
 const polygon=poly=>poly.length&&ringContains(poly[0])&&!poly.slice(1).some(ringContains);
 return geom.type==='Polygon'?polygon(geom.coordinates):geom.type==='MultiPolygon'?geom.coordinates.some(polygon):false;
}
function setHyperionFocus(id){
 hyperionFocusedId=id;
 $('card').querySelectorAll('[data-hyperion-card]').forEach(el=>el.classList.toggle('focused-hyperion-scene',rows[+el.dataset.hyperionCard]?.id===id));
 drawHyperFootprints(rows.find(r=>r.id===id));
}
function focusHyperionResult(id){
 if(step!==3||dataType!=='hyperspectral'||hyperSensor!=='hyperion'||hyperionDownloadPage)return;
 const i=rows.findIndex(r=>r.id===id);if(i<0)return;
 hyperionFocusedId=id;
 const targetPage=Math.floor(i/100);
 // Keep existing form controls intact when the card is already on this page.
 if(targetPage!==hyperionResultPage||!$('hyperionScene'+i)){hyperionResultPage=targetPage;hyperionReview();}
 else setHyperionFocus(id);
 const el=$('hyperionScene'+i);if(el){el.classList?.add('focused-hyperion-scene');el.scrollIntoView?.({block:'nearest',behavior:'smooth'});}
 drawHyperFootprints(rows[i]);persistWizard();
}
function chooseHyperionFootprint(row,event){
 if(step!==3||dataType!=='hyperspectral'||hyperSensor!=='hyperion'||hyperionDownloadPage)return;
 const point=event?.latlng;if(!point){if(row)focusHyperionResult(row.id);return}
 const selected=new Set(ids);
 const choices=rows.filter(r=>r.foot&&(r===row||((hyperionAllIntersecting||selected.has(r.id)||r.id===hyperionFocusedId)&&hyperionFootprintContains(r.foot,point.lng,point.lat))));
 if(!choices.length)return;
 if(choices.length===1||typeof L.popup!=='function'){focusHyperionResult(choices[0].id);return}
 const content=document.createElement('div');
 const title=document.createElement('b');title.textContent=T('مشاهد متداخلة — اختر مشهدًا','Overlapping scenes — choose one');content.appendChild(title);
 const list=document.createElement('div');list.className='hyperion-overlap-list';content.appendChild(list);
 for(const scene of choices){const button=document.createElement('button');button.type='button';button.textContent=(scene.date||'')+' · '+(scene.displayId||scene.id);button.onclick=()=>{map.closePopup();focusHyperionResult(scene.id)};list.appendChild(button)}
 L.popup({maxWidth:340}).setLatLng(point).setContent(content).openOn(map);
}
function drawHyperFootprints(focus=null){
 outlines.clearLayers();
 const isHyperion=dataType==='hyperspectral'&&hyperSensor==='hyperion';
 const selected=new Set(ids);
 if(!isHyperion){
  releaseHyperionRenderer();
  // Original EMIT behavior: only selected scenes and an explicitly previewed scene.
  for(const r of rows)if(r.foot&&(selected.has(r.id)||r===focus)){
   L.geoJSON(r.foot,{style:{color:r===focus?'#f3aa27':'#1665a8',weight:r===focus?3:2,dashArray:'5 5',fillOpacity:.03}}).addTo(outlines);
  }
  return;
 }
 if(focus?.id!=null)hyperionFocusedId=focus.id;
 const active=step===3&&!hyperionDownloadPage;
 const focusedId=active?hyperionFocusedId:null;
 const visible=rows.filter(r=>r.foot&&(hyperionAllIntersecting||selected.has(r.id)||r.id===focusedId));
 if(!visible.length){releaseHyperionRenderer();return}
 if(typeof L.canvas==='function'&&!hyperionFootRenderer)hyperionFootRenderer=L.canvas({pane:'hyperionFootPane',padding:.25,tolerance:5});
 // Paint available first, selected next, active last: colors remain visible in overlaps.
 const rank=r=>r.id===focusedId?2:selected.has(r.id)?1:0;
 visible.sort((a,b)=>rank(a)-rank(b));
 for(const r of visible){
  const focused=r.id===focusedId,checked=selected.has(r.id);
  const color=focused?'#ff3030':checked?'#0085ff':'#d28c38';
  const layer=L.geoJSON(r.foot,{pane:'hyperionFootPane',...(hyperionFootRenderer?{renderer:hyperionFootRenderer}:{}),
   interactive:active,bubblingMouseEvents:false,
   style:{color,fillColor:color,weight:focused?4:checked?3:1.5,opacity:focused||checked?1:.85,fillOpacity:focused?.24:checked?.18:.09}}).addTo(outlines);
  if(active&&layer?.on){
   layer.on('click',e=>chooseHyperionFootprint(r,e));
   if(layer.bindTooltip){const node=document.createElement('span');node.textContent=(r.date||'')+' · '+(r.displayId||r.id);layer.bindTooltip(node,{sticky:true})}
  }
 }
}
// An empty canvas above other map layers would still intercept their mouse events.
function releaseHyperionRenderer(){
 if(!hyperionFootRenderer)return;
 if(map.hasLayer(hyperionFootRenderer))map.removeLayer(hyperionFootRenderer);
 hyperionFootRenderer=null;
}
function updateHyperSelection(draw=true){
 if(!$('hyperSelection'))return;
 const chosen=rows.filter(r=>ids.includes(r.id));
 const complete=chosen.length&&chosen.every(r=>r.preflight?.known===3);
 const bytes=chosen.reduce((n,r)=>n+(r.preflight?.bytes||0),0);
 const rate=bytes*8/1e6/lineSpeed/60;
 $('hyperSelection').textContent=T('المشاهد المحددة: ','Selected scenes: ')+chosen.length+' / '+rows.length+(bytes?' · '+(complete?'':'≥ ')+(bytes/1e6).toFixed(1)+' MB · ~ '+(complete?'':'≥ ')+rate.toFixed(1)+' '+T('دقيقة','min'):'');
 $('hyperAdvice').innerHTML=tip(!rows.length?T('غيّر الفترة أو المنطقة وأعد البحث.','Change the date range or area and search again.'):!chosen.length?T('اختر مشهدًا؛ اختر المرشّح للبدء إذا كان متاحًا.','Choose a scene; start with the suggested scene if available.'):chosen.some(r=>r.missing.length)?T('بعض المشاهد لا تتضمن روابط متوقعة لكل الملفات المطلوبة. راجعها قبل التنزيل.','Some selected scenes lack expected links for all required files. Review them before downloading.'):chosen.some(r=>r.preflight?.files?.some(f=>['auth','not_found','unexpected','unavailable'].includes(f.status)))?T('بعض الروابط تحتاج مراجعة أو مصادقة NASA. راجع حالة الملفات.','Some links need review or NASA authentication. Check the file status.'):T('راجع تغطية المشاهد وحدودها على الخريطة. نسبة السحب غير المعروفة لا تعني عدم وجود سحب.','Review scene coverage and outlines on the map. Unknown cloud does not mean cloud-free.'));
 $('next').disabled=!ids.length||hyperMetadataOnly||busy;
 if(draw)drawHyperFootprints();
}
function showHyperEstimate(r,i,pending=false){
 const el=$('hyperEst'+i);if(!el)return;
 const check=r.preflight;
 if(hyperCheckMode==='catalog'||!settings?.saved){
  el.textContent=hyperCheckMode==='catalog'?T('الكتالوج فقط · حجم الملفات غير مفحوص','Catalog only · file sizes unchecked'):T('يلزم اتصال حساب NASA لفحص الروابط والأحجام','Connect NASA account to check links and sizes');
  return;
 }
 if(!check){el.textContent=pending?T('جارٍ فحص الروابط…','Checking links…'):T('في انتظار فحص الروابط','Link check queued');return}
 const partial=check.known<3?'≥ ':'';
 const size=check.known?partial+(check.bytes/1e6).toFixed(1)+' MB · ~ '+partial+(check.bytes*8/1e6/lineSpeed/60).toFixed(1)+' '+T('دقيقة','min'):T('الحجم والوقت غير متاحين','Size & time unavailable');
 const labels={reachable:T('متاح','Reachable'),auth:T('مصادقة مطلوبة','Authorization required'),missing:T('غير موجود في الكتالوج','Missing from catalog'),not_found:T('الرابط غير موجود','Not found'),unexpected:T('استجابة غير متوقعة','Unexpected response'),unavailable:T('تعذر الفحص','Check unavailable'),unverified:T('غير مؤكد','Unverified')};
 el.innerHTML='<div>'+esc(size)+' · '+T('روابط متاحة ','Reachable links ')+check.reachable+'/3</div><small>'+check.files.map(f=>esc(f.type+': '+(labels[f.status]||labels.unverified))).join(' · ')+'</small>';
}
async function checkHyperLinks(){
 const serial=++hyperScanSerial,list=rows.slice();
 const active=()=>serial===hyperScanSerial&&step===3&&dataType==='hyperspectral'&&!emitDownloadPage;
 $('hyperRecheck').disabled=hyperCheckMode==='catalog'||!settings?.saved;
 list.forEach((r,i)=>showHyperEstimate(r,i));
 if(hyperCheckMode==='catalog'||!settings?.saved)return;
 const order=list.map((r,i)=>i).sort((a,b)=>Number(ids.includes(list[b].id))-Number(ids.includes(list[a].id)));
 let pos=0;
 async function worker(){while(pos<order.length&&active()){
  const i=order[pos++],r=list[i];if(r.preflight)continue;
  showHyperEstimate(r,i,true);
  try{const check=await api('emitPreflight',{id:r.id});if(!active())return;r.preflight=check;showHyperEstimate(r,i);updateHyperSelection(false);persistWizard()}
  catch(e){if(active()&&$('hyperEst'+i))$('hyperEst'+i).textContent=T('تعذر فحص الروابط. أعد المحاولة.','Link check unavailable. Retry.')}
 }}
 await Promise.all([worker(),worker()]);
}
function emitDownloadProgressPage(){
 $('card').innerHTML=head(T('تنزيل EMIT','EMIT download'),T('متابعة تنزيل ملفات المنتج والتحقق من سلامتها.','Monitor product downloads and verify file integrity.'))+
 '<div class="emit-download-panel"><h3>'+T('حالة التنزيل','Download status')+'</h3><div id="emitDownloadStatus" role="status" aria-live="polite"></div><div id="emitDownloadFiles"></div></div>';
 api('emitDownloadStatus').then(s=>{drawEmitDownloadState(s);if(s.status==='downloading')pollEmitDownload()}).catch(e=>{const el=$('emitDownloadStatus');if(el)el.textContent=T('تعذر قراءة حالة التنزيل: ','Could not read download status: ')+e.message});
}
function drawEmitDownloadState(s){
 const status=$('emitDownloadStatus'),files=$('emitDownloadFiles');if(!status||!files)return;
 const pct=s.progress||0;
 const messages={downloading:T('جارٍ تنزيل ملفات EMIT والتحقق منها','Downloading and verifying EMIT files'),complete:T('اكتمل تنزيل جميع ملفات EMIT والتحقق منها بنجاح','All EMIT files downloaded and verified'),failed:T('فشل التنزيل أو التحقق','Download or validation failed'),cancelled:T('تم إيقاف التنزيل. يمكن استكمال الملفات الجزئية بإعادة المحاولة.','Download stopped. Partial files can be resumed on retry')};
 const currentMB=((s.file_bytes||0)/1024/1024).toFixed(1),totalMB=s.file_total_bytes?((s.file_total_bytes)/1024/1024).toFixed(1):'—';
 const speedMB=((s.speed_bps||0)/1024/1024).toFixed(2),downloadedMB=((s.downloaded_bytes||0)/1024/1024).toFixed(1),totalDownloadMB=((s.download_total_bytes||0)/1024/1024).toFixed(1),eta=s.eta_seconds==null?'—':(s.eta_seconds>=3600?Math.floor(s.eta_seconds/3600)+'h '+Math.floor((s.eta_seconds%3600)/60)+'m':s.eta_seconds>=60?Math.floor(s.eta_seconds/60)+'m '+(s.eta_seconds%60)+'s':s.eta_seconds+'s');
 const active=Object.values(s.active_files||{});
 status.innerHTML='<p>'+esc(messages[s.status]||s.message||'')+'</p><progress max="100" value="'+pct+'"></progress><small>'+pct+'% · '+(s.completed_files||0)+' / '+(s.total_files||0)+' '+T('ملفات مكتملة','files complete')+'</small>'+
 (s.status==='downloading'?'<p>'+T('السرعة الإجمالية','Total speed')+': <b>'+speedMB+' MiB/s</b> · '+T('الوقت المتبقي','ETA')+': <b>'+eta+'</b> · '+T('الاتصالات المتوازية','Parallel connections')+': '+(s.parallel_limit||3)+'</p><small>'+downloadedMB+' / '+totalDownloadMB+' MiB '+T('تم تنزيلها','downloaded')+'</small>':'')+
 (active.length?'<div class="emit-active-files">'+active.map(f=>'<div><small dir="ltr">'+esc(f.filename)+' · '+(f.bytes/1024/1024).toFixed(1)+' / '+(f.total?((f.total/1024/1024).toFixed(1)):'—')+' MiB</small></div>').join('')+'</div>':(s.current_file?'<p dir="ltr">'+esc(s.current_file)+' · '+currentMB+' / '+totalMB+' MiB</p>':''))+
 (s.status==='downloading'?'<button type="button" id="stopEmitDownload">'+T('إيقاف التنزيل','Stop download')+'</button>':'')+(s.message&&s.status==='failed'?'<p class="alert">'+esc(s.message)+'</p>':'');
 const completedFiles=Array.isArray(s.files)?s.files:[];
 if(completedFiles.length)files.innerHTML=completedFiles.map(f=>'<article class="emit-result-card"><b>'+esc(f.type)+' · '+esc(f.filename)+'</b><small dir="ltr">'+(f.size/1024/1024).toFixed(1)+' MiB · SHA-256 '+esc((f.sha256||'').slice(0,16))+'… · '+esc(f.status)+'</small></article>').join('');
 if(Array.isArray(s.granules))files.innerHTML=s.granules.map(g=>'<article class="emit-result-card"><b>'+esc(g.granule_id)+'</b><div>'+esc(g.status)+'</div>'+(g.files||[]).map(f=>'<small dir="ltr">✓ '+esc(f.filename)+' · '+(f.size/1024/1024).toFixed(1)+' MiB · SHA-256 '+esc((f.sha256||'').slice(0,16))+'…</small>').join('')+'</article>').join('');
 if(s.status==='downloading'&&$('stopEmitDownload'))$('stopEmitDownload').onclick=async()=>{await api('emitDownloadStop');$('stopEmitDownload').disabled=true};
 if(s.status==='complete')files.insertAdjacentHTML('beforeend','<p class="success">'+T('اكتمل تنزيل المنتجات والتحقق من سلامتها.','All products downloaded and verified.')+'</p>');
 if(s.status==='failed'||s.status==='cancelled')files.insertAdjacentHTML('beforeend','<p class="alert">'+T('يمكنك الضغط على زر إعادة المحاولة أدناه لاستكمال الملفات الناقصة.','Use the retry action below to resume missing files.')+'</p>');
 const next=$('next');
 if(next&&step===3&&dataType==='hyperspectral'){
  next.disabled=s.status==='downloading';
  next.textContent=s.status==='downloading'?T('جارٍ التنزيل...','Downloading...'):s.status==='complete'?T('العودة للمعاينة','Back to preview'):T('إعادة المحاولة / استكمال','Retry / resume');
 }
}
async function pollEmitDownload(){
 try{
  const s=await api('emitDownloadStatus');drawEmitDownloadState(s);
  if(s.status==='downloading')window.emitPollTimer=setTimeout(pollEmitDownload,1000);
 }catch(e){const status=$('emitDownloadStatus');if(status)status.textContent=T('تعذر تحديث حالة التنزيل: ','Could not refresh download status: ')+e.message}
}

function metadataPreview(){
 if(!rows.length)return
 const list=rows, selected=Math.max(0,list.findIndex(r=>ids.includes(r.id)))
 popup.classList.add('large')
 popup.innerHTML='<button type="button" id="exit" class="modal-close" aria-label="'+T('إغلاق','Close')+'">×</button>'+head(T('معاينة البيانات الوصفية','Metadata preview'),T('سجل الكتالوج كما ورد من المصدر، دون تنزيل الباندات أو تغييرها.','Original catalog record; no band download or modification.'))+'<select id="metadataScene" dir="ltr">'+list.map((r,i)=>'<option value="'+i+'">'+esc(r.date+' · '+r.id)+'</option>').join('')+'</select><div id="metaResult" role="status"></div><button id="saveMetadata" disabled>'+T('حفظ JSON','Save JSON')+'</button>'
 popup.showModal();$('exit').onclick=closeUI;$('metadataScene').value=selected
 let serial=0, current=null
 async function show(){const n=++serial;current=null;$('saveMetadata').disabled=true;$('metaResult').textContent=T('جارٍ تجهيز السجل…','Loading record…')
 try{const m=await api('metadata',{id:list[+$('metadataScene').value].id});if(n!==serial||!$('metaResult')||!popup.open)return;current=m.catalog
 const d=m.summary,p=m.catalog.properties||m.catalog.umm||m.catalog
 const entries=[[T('المعرف','Scene ID'),d.id],[T('تاريخ التصوير','Acquisition date'),p.datetime||p.time_start||d.date],[T('المصدر','Provider'),m.provider],[T('مستوى المعالجة','Processing product'),m.product],[T('تغطية حدود المنطقة','Footprint coverage'),d.cover+'%'],[T('سحب المشهد','Scene cloud'),d.cloud==null?'—':d.cloud+'%'],[T('الباندات المتاحة','Available bands'),m.files.join(' · ')],[T('الباندات الناقصة','Missing bands'),d.missing.join(' · ')||'—'],[T('ملفات Metadata','Metadata assets'),m.metadata_files.join(' · ')||'—'],[T('المنصة','Platform'),p.platform||p.Platforms?.map(x=>x.ShortName).join(', ')||'—'],[T('الإسقاط','Projection'),p['proj:epsg']||p['proj:code']||'—'],[T('الدقة المكانية المعلنة','Catalog GSD'),p.gsd||d.gsd||'—']]
 $('metaResult').innerHTML='<dl class="metadata-grid">'+entries.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd dir="auto">'+esc(v??'—')+'</dd>').join('')+'</dl><details><summary>'+T('السجل الأصلي الكامل (JSON)','Full original record (JSON)')+'</summary><pre class="metadata-json" dir="ltr"></pre></details>'
 $('metaResult').querySelector('pre').textContent=JSON.stringify(m.catalog,null,2);$('saveMetadata').disabled=false
 }catch(e){if(n===serial&&$('metaResult'))$('metaResult').textContent=T('تعذرت معاينة البيانات الوصفية','Metadata preview failed')}}
 $('metadataScene').onchange=show;$('saveMetadata').onclick=()=>{if(!current)return;const url=URL.createObjectURL(new Blob([JSON.stringify(current,null,2)],{type:'application/json'}));let a=document.createElement('a');a.href=url;a.download=list[+$('metadataScene').value].id.replace(/[^a-zA-Z0-9_.-]/g,'_')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};show()
}
function third(){
 estimateSerial++;
 $('card').innerHTML=head(T('راجع الاختيار','Review selection'),T('الدرجة من 100 للكتالوج فقط. الفحص الطيفي منفصل.','Catalog score only. Spectral screening is separate.'))+
 '<div id="info"></div><div class="list">'+rows.map((r,i)=>'<label class="scene"><b>'+r.score+'/100</b><input type="checkbox" id="r'+i+'" '+(ids.includes(r.id)?'checked':'')+'> '+r.date+' '+(r.auto?'<span class="pill">'+T('مرشّح','Suggested')+'</span>':'')+'<small dir="ltr">'+esc(r.id)+(r.gsd?' · GSD '+r.gsd+' m (sensor)':'')+'</small><div class="row"><span>'+T('التغطية ','Coverage ')+r.cover+'%</span><span>'+T('السحب ','Cloud ')+(r.cloud==null?'—':r.cloud+'%')+'</span></div><small dir="ltr">'+esc(r.need.join(' · ')||'Metadata')+(r.need.length?' · '+r.need.filter(n=>!r.missing.includes(n)).length+'/'+r.need.length:'')+'</small><small class="sceneEstimate" id="est'+i+'" role="status">'+T('جارٍ تقدير الحجم والوقت…','Estimating size & time…')+'</small><div class="alert">'+esc(r.flags.join(' · '))+(r.missing.length?T(' ناقص ',' Missing ')+esc(r.missing.join(', ')):'')+'</div></label>').join('')+'</div>'+
 (q.sensor!=='mx'&&q.mode!=='meta'?'<label><input type="checkbox" id="merge" '+(merge?'checked':'')+'> '+T('دمج المشاهد وحفظ الناتج فقط (بدون قص)','Merge scenes, save merged result only (no clipping)')+'</label>':'')+
 '<div id="advise"></div><details><summary>'+T('كيف تم التقييم؟','How are scenes ranked?')+'</summary>'+T('خصم حتى 55 للسحب على كامل المشهد، و25 لنقص التغطية و20 للباندات الناقصة، وخصومات إضافية لمشاكل المستشعر. التغطية تقريبية من الحدود. لا نؤكد سلامة الطيف أو الموقع من الكتالوج.','Up to 55 off for scene cloud, 25 for incomplete coverage and 20 for missing bands, plus sensor penalties. Footprint coverage is approximate. Spectral and geometric integrity are unverified.')+'</details><p class="path">'+esc(settings.path)+'</p>'
 if(q.mode!=='meta'){
 $('info').insertAdjacentHTML('afterend','<div class="tip"><label for="qualityLevel">'+T('مستوى فحص الجودة','Quality screening level')+'</label><select id="qualityLevel"><option value="disabled">'+T('بدون فحص جودة الصور','Disabled • no image QA')+'</option><option value="fast">'+T('سريع • سلامة الملفات والتغطية','Fast • file integrity & coverage')+'</option><option value="balanced">'+T('متوازن • إحصاءات وأقنعة الجودة','Balanced • statistics & quality masks')+'</option><option value="strict">'+T('صارم • تشوهات دورية ومحاذاة هندسية','Strict • periodic artifacts & alignment')+'</option></select><label><input id="alternate" type="checkbox"> '+T('علاج نقص التغطية تلقائيًا','Automatically fill coverage gaps')+'</label><small>'+T('قد ينزّل البرنامج مشاهد إضافية لسد الفجوات ضمن التاريخ والسحب المحددين. العلاج العادي يعمل عند تفعيل الدمج ويتحقق من التغطية فقط؛ الفحص الصارم يطبق اختبارات الجودة المتاحة. عطّل البدائل للالتزام بالمشاهد المحددة.','May download extra scenes within your dates and cloud limit. Basic recovery runs with mosaic enabled and checks valid coverage only; strict mode also applies available quality tests. Disable replacements to keep your selection.')+'</small></div>')
 $('qualityLevel').value=qualityLevel;$('alternate').checked=replaceScenes;$('alternate').disabled=false;
 $('alternate').parentElement.insertAdjacentHTML('afterend','<label><input id="comprehensiveRaster" type="checkbox" '+(q.comprehensiveRaster?'checked':'')+'> '+T('التحقق من قابلية قراءة جميع كتل الراستر (أبطأ)','Verify every raster block (slower)')+'</label>');
 $('comprehensiveRaster').onchange=()=>{q.comprehensiveRaster=$('comprehensiveRaster').checked;persistWizard()}
 $('qualityLevel').onchange=()=>{qualityLevel=$('qualityLevel').value;strict=qualityLevel==='strict'}
 $('alternate').onchange=()=>replaceScenes=$('alternate').checked
 $('alternate').parentElement.insertAdjacentHTML('afterend','<details><summary>'+T('إعدادات البدائل','Replacement options')+'</summary><label>'+T('الحد الأقصى للبدائل الإضافية','Maximum extra candidates')+'</label><select id="alternatives">'+[5,10,20,50].map(n=>'<option>'+n+'</option>').join('')+'</select></details>')
 $('alternatives').value=alternatives;$('alternatives').onchange=()=>alternatives=+$('alternatives').value
 }
 $('info').insertAdjacentHTML('beforebegin','<details><summary>'+T('إعدادات الفحص الأونلاين','Online inspection settings')+'</summary><label>'+T('الفحص التلقائي لكل مشهد','Automatic check for every scene')+'</label><select id="preflightLevel"><option value="catalog">'+T('سريع • الكتالوج فقط','Fast • catalog only')+'</option><option value="headers">'+T('متوازن • روابط وأحجام أونلاين','Balanced • online links & sizes')+'</option><option value="range">'+T('موسع • اختبار Range','Extended • Range checks')+'</option></select><label>'+T('أقصى عدد روابط للفحص لكل مشهد','Maximum link checks per scene')+'</label><input id="probeLimit" type="number" min="1" max="100" value="'+probeLimit+'"><small>'+T('لا تُحفظ صور أثناء الفحص.','No imagery is saved during checks.')+'</small></details>');
 $('preflightLevel').value=preflightMode;$('preflightLevel').onchange=()=>{preflightMode=$('preflightLevel').value;autoEstimate()};
 $('probeLimit').onchange=()=>{probeLimit=Math.max(1,Math.min(100,+$('probeLimit').value||24));$('probeLimit').value=probeLimit;autoEstimate()};
 $('info').insertAdjacentHTML('beforebegin','<button id="showPreview" class="wide">'+T('معاينة ومقارنة الباندات','Preview & compare bands')+'</button>')
 $('showPreview').onclick=compareImages
 $('showPreview').insertAdjacentHTML('afterend','<button id="showMetadata" class="wide">'+T('معاينة البيانات الوصفية (Metadata)','Preview metadata')+'</button>')
 $('showMetadata').onclick=metadataPreview
 $('showPreview').disabled=!rows.some(r=>r.bands.length)
 $('info').insertAdjacentHTML('afterend','<div class="row"><button id="suggested">'+T('المشاهد المرشحة','Suggested')+'</button><button id="allScenes">'+T('تحديد الكل','Select all')+'</button><button id="noScenes">'+T('إلغاء التحديد','Clear')+'</button></div>')
 function choose(pred){ids=rows.filter(pred).map(r=>r.id);rows.forEach((r,i)=>$('r'+i).checked=ids.includes(r.id));preview()}
 $('suggested').onclick=()=>choose(r=>r.auto);$('allScenes').onclick=()=>choose(()=>true);$('noScenes').onclick=()=>choose(()=>false)
 if(q.mode!=='meta'){
 $('info').insertAdjacentHTML('afterend','<label>ENVI</label><select id="envi"><option value="">'+T('GeoTIFF فقط','GeoTIFF only')+'</option><option value="bsq">GeoTIFF + BSQ</option><option value="bil">GeoTIFF + BIL</option><option value="bip">GeoTIFF + BIP</option></select>')
 $('envi').value=envi;$('envi').onchange=()=>envi=$('envi').value
 }
 rows.forEach((r,i)=>{$('r'+i).onchange=()=>{ids=rows.filter((_,j)=>$('r'+j).checked).map(x=>x.id);preview()}})
 if($('merge'))$('merge').onchange=()=>{merge=$('merge').checked;preview()}
 preview();autoEstimate()
}
async function preview(){
 outlines.clearLayers();const chosen=rows.filter(r=>ids.includes(r.id))
 chosen.forEach(r=>L.geoJSON(r.foot,{style:{color:'#1665a8',weight:2,dashArray:'5 5',fillOpacity:.05}}).addTo(outlines))
 $('next').disabled=!ids.length
 $('info').textContent=ids.length+' / '+rows.length+T(' مشهد محدد',' selected')
 $('advise').innerHTML=tip(!ids.length?(rows.length&&rows.every(r=>r.missing.length)?T('لا يوجد مشهد يحتوي كل الباندات المطلوبة في نتائج الكتالوج. ارجع ووسّع التاريخ أو عدد السجلات.','No result contains all requested bands. Go back and widen dates or catalog limit.'):T('اختر مشهدًا أو عدّل الفترة.','Choose a scene or change dates.')):merge&&q.mode!=='meta'?T('الدمج يستخدم أول بكسل صالح حسب الترتيب، وقد يحتوي سحبًا. اختَر تواريخ متقاربة وراجع توافق المعايرة.','First valid pixel wins, including possible clouds. Choose close dates and verify calibration.'):T('تُحفظ البيانات الوصفية لكل مشهد في مجلد مستقل.','Each scene gets its own metadata folder.'))
 if((q.sensor==='a'||q.provider==='hls')&&!settings.saved)$('advise').innerHTML+='<p class="alert">'+T('بدون رمز NASA قد يتوفر سجل الكتالوج فقط. أضف الرمز من الإعدادات.','Only the catalog record may be available without a NASA token in Settings.')+'</p>'
 if(ids.length){
 const request=ids;
 try{let a=await api('coverage',{ids});if(request===ids&&$('info'))$('info').textContent+=T(' • حدود الكتالوج ',' · Footprints ')+a.cover+'%'}catch(e){fault(e)}
 }
}
function showSceneEstimate(i,a){
 const el=$('est'+i);if(!el)return;
 const m=a.bytes*8/1e6/lineSpeed/60, partial=a.known<a.files?'≥ ':'';
 el.textContent=(a.known?partial+(a.bytes/1048576).toFixed(1)+' MiB · ~ '+partial+m.toFixed(1)+' '+T('دقيقة','min'):T('الحجم والوقت غير متاحين','Size & time unavailable'))+' · '+(a.checked?T('روابط ','Links ')+a.reachable+'/'+a.checked:T('كتالوج','Catalog'))+(a.known<a.files?' · '+T('حجم جزئي','Partial size'):'')+(a.issues.length?' · '+T('روابط تحتاج مراجعة','Links need review'):'');
 if(a.missing.length)el.textContent+=' · '+T('باندات مطلوبة ناقصة','Requested bands missing');
 if(a.checked&&a.checked<a.files)el.textContent+=' · '+T('فحص جزئي للروابط','Partial link check');
 el.title=T('تقدير تقريبي بناءً على أحجام الكتالوج. ','Approximate estimate based on catalog-reported sizes. ')+a.known+'/'+a.files+' '+T('أحجام معروفة','known sizes')+'\n'+a.issues.map(x=>x.name+': '+x.status).join('\n');
}
async function autoEstimate(){
 const serial=++estimateSerial, list=rows.slice(),level=preflightMode,limit=probeLimit;
 list.forEach((r,i)=>{r.estimate=null;const e=$('est'+i);if(e)e.textContent=T('جارٍ الفحص…','Checking…')});
 const order=list.map((r,i)=>i).sort((a,b)=>Number(ids.includes(list[b].id))-Number(ids.includes(list[a].id)));let pos=0;
 async function worker(){while(pos<order.length&&serial===estimateSerial&&step===3&&$('est0')){
 const i=order[pos++],r=list[i];try{const a=await api('preflight',{ids:[r.id],level,limit});if(serial!==estimateSerial||rows[i]!==r||step!==3)return;r.estimate=a;showSceneEstimate(i,a)}catch(e){if(serial===estimateSerial&&rows[i]===r&&$('est'+i))$('est'+i).textContent=T('تعذر الفحص الأونلاين','Online check unavailable')}
 }}
 await Promise.all([worker(),worker()]);
}
function progress(){
 let j=job
 $('card').innerHTML=head(j.busy?T('جارٍ التحميل والمعالجة','Downloading & processing'):j.cancelled?T('توقّف التحميل','Stopped'):j.failed||j.errors?T('أخطاء في بعض الملفات أو العمليات','Some files or operations failed'):j.warnings?.length?T('اكتمل التحميل مع تنبيه للتغطية','Downloaded with coverage warning'):T('اكتمل التحميل','Download complete'),esc(j.file||''))+
 '<progress value="'+j.done+'" max="'+j.total+'"></progress><p dir="ltr">'+j.done+' / '+j.total+' · '+(j.mb||0)+' MB '+(j.size?'/ '+j.size+' MB':'')+'</p><p class="path">'+esc(j.path)+'</p>'+
 (j.errors||j.failed?'<div class="alert">'+T('راجع Quality.json أو report.json إن وُجد. تأكد من الاتصال وصلاحية رمز NASA عند الحاجة.','Check Quality.json or report.json if available. Verify connection and NASA token if required.')+'</div>':'')+
 '<button class="wide" id="open">'+T('فتح مجلد النتائج','Open results folder')+'</button>'+tip(T('ستجد تفاصيل الجودة والمصادر في report.json وملفات كل مشهد في Metadata.','See report.json for quality checks and sources. Each scene has a Metadata folder.'))
 if(j.speed&&!j.paused)$('card').querySelector('progress').insertAdjacentHTML('afterend','<div dir="ltr">'+j.speed+' MB/s · '+(j.eta==null?'—':j.eta+' s')+'</div>')
 if(j.busy&&!j.local){
 $('card').insertAdjacentHTML('afterbegin','<button class="wide" id="pause">'+(j.paused?T('استكمال','Resume'):T('إيقاف مؤقت','Pause'))+'</button>')
 $('pause').onclick=async()=>{job=await api('pause');progress()}
 }
 if(j.bandSummary){
 const z=j.bandSummary
 $('card').querySelector('progress').insertAdjacentHTML('afterend','<div class="tip">BandChecks.xlsx<br>'+T('تم الفحص ','Screened ')+z.screened+T(' • راجع ',' · Review ')+z.review+T(' • غير متحقق ',' · Unverified ')+z.unverified+'</div>')
 }
 if(j.recovery){
 const r=j.recovery, reasons={checking:T('جاري فحص المشاهد','Checking scenes'),complete:T('اكتملت التغطية على شبكة الفحص','Coverage complete on inspection grid'),candidate_limit:T('تم بلوغ حد المشاهد البديلة','Alternative limit reached'),no_more_candidates:T('لا توجد مشاهد أخرى مطابقة في النتائج المتاحة','No more matching scenes in available results'),recovery_disabled:T('البحث عن البدائل غير مفعّل','Replacement search disabled'),grid_limit:T('مساحة المنطقة خارج حدود فحص التغطية','AOI outside coverage grid limits'),mixed_platforms:T('اختيار أقمار Landsat مختلفة؛ لم يطبق العلاج التلقائي','Mixed Landsat platforms; automatic recovery skipped')};
 $('card').querySelector('progress').insertAdjacentHTML('afterend','<div class="tip"><b>'+T('العلاج التلقائي للتغطية','Automatic coverage recovery')+'</b><br>'+T('البدائل المفحوصة: ','Alternatives checked: ')+(r.extra??0)+' / '+(r.limit??0)+' · '+T('التغطية: ','Coverage: ')+(r.coverage==null?'—':r.coverage+'%')+'<br>'+esc(reasons[r.reason]||r.reason)+(r.expanded?'<br>'+T('تمت محاولة توسيع نتائج الكتالوج دون تغيير شروط البحث.','Attempted expanded catalog search without changing filters.'):'')+'</div>');
 }
 if(j.expected_files!=null)$('card').querySelector('progress').insertAdjacentHTML('afterend','<p>'+T('ملفات المصدر الناجحة: ','Successful source files: ')+j.downloaded_files+' / '+j.expected_files+(j.output_bands!=null?' · '+T('الباندات الناتجة: ','Output bands: ')+j.output_bands:'')+'</p>');
 if(j.screen){
 const labels={pass:T('اجتاز الفحص','Passed'),partial:T('تغطية جزئية','Partial'),reject:T('مستبعد','Rejected'),review:T('مراجعة مطلوبة','Review'),unverified:T('غير متحقق','Unverified')}
 $('card').querySelector('progress').insertAdjacentHTML('afterend','<h3>Quality · Quality.xlsx / Optical.json</h3>'+(j.combined!=null?T('التغطية المشتركة بعد الاختيار ','Selected coverage ')+j.combined+'%':'')+j.screen.map(r=>'<div class="scene">'+(r.selected?'✓ ':'')+esc(r.date||r.id)+' · '+(r.check_mode==='basic_coverage'?(r.status==='pass'?T('تغطية صالحة','Valid coverage'):r.status==='partial'?labels.partial:labels[r.status]):labels[r.status])+'<br>'+ (r.common!=null?T('مشترك ','Common ')+r.common+'% · '+T('صالح حسب الفحص ','Valid by checks ')+r.usable+'%':'')+'<div class="alert">'+esc([...(r.critical||[]),...(r.warnings||[])].join(' · '))+'</div></div>').join(''))
 }
 if(!j.busy){
 if(j.warnings?.length)$('card').innerHTML+='<div class="tip">'+T('تنبيه: قد تكون الملفات سليمة لكن التغطية ليست كاملة.','Warning: files may be intact but coverage is incomplete.')+'<br>'+j.warnings.map(esc).join('<br>')+'</div>';
 const details=(j.quality||[]).map(v=>'<p>'+esc(v.file)+' · '+T('سحب ','Cloud ')+v.cloud+'% · '+T('ظلال ','Shadow ')+v.shadow+'%</p>').join('')
 if(details)$('card').innerHTML+='<h3>'+T('الجودة داخل المنطقة','Quality inside your area')+'</h3>'+details
 if(j.issues?.length)$('card').innerHTML+='<h3>'+T('ملفات أو عمليات تعذّرت','Files or operations that failed')+'</h3>'+j.issues.map(x=>'<p class="path">'+esc(x)+'</p>').join('')
 }
 $('open').onclick=()=>api('open')
 if(!j.busy&&j.jobId&&(j.failed||j.errors||j.cancelled||j.warnings?.length)){
 $('open').insertAdjacentHTML('afterend','<button class="wide" id="retryJob">'+T('إعادة محاولة / استكمال المهمة','Retry / resume job')+'</button>');$('retryJob').onclick=()=>resumeJob(j.jobId);
 }
 $('next').disabled=!!((j.stop||j.local)&&j.busy);$('next').textContent=j.busy?T('إيقاف','Stop'):T('بحث جديد','New search')
}
$('back').onclick=()=>{if(hyperionSearchRunning){hyperionSearchUiSerial++;hyperionSearchRunning=false;busy=false;api('hyperionSearchStop').catch(()=>{})}if(step===3&&dataType==='hyperspectral'&&hyperSensor==='hyperion'&&hyperionDownloadPage){hyperionDownloadPage=false;persistWizard();render();return}if(step===3&&dataType==='hyperspectral'&&emitDownloadPage){emitDownloadPage=false;persistWizard();render();return}step--;render()}
$('next').onclick=async()=>{
 if(job){if(job.busy){await api('stop');$('next').disabled=true}else{job=null;step=1;render()}return}
 if(step===1){step=2;render();return}
 if(step===2){await executeSearchAndOpenPreview();return}
 if(step===3){
  if(dataType==='hyperspectral'&&hyperSensor==='hyperion'){
   if(!hyperionDownloadPage){
    if(!ids.length||hyperionMetadataOnly)return;
    const productChoices={};for(const id of ids)productChoices[id]=hyperionProductChoices[id];
    try{const existing=await api('hyperionDownloadStatus');if(existing.status==='downloading'){hyperionDownloadPage=true;persistWizard();render();pollHyperionDownload();return}
     busy=true;hyperScanSerial++;$('next').disabled=true;$('next').textContent=T('جارٍ بدء التنزيل...','Starting download...');
     await api('hyperionDownload',{ids,productChoices,bandNumberPrefix:q.prefix!==false,spectralTypePrefix:q.spectralTypePrefix!==false,qualityScreening:hyperionQualityScreening,qualityLevel:hyperionQualityLevel,qualityFilenameStatus:hyperionQualityScreening&&hyperionQualityFilenameStatus,qualityReport:hyperionQualityScreening&&hyperionQualityReport});busy=false;hyperionDownloadPage=true;persistWizard();render();pollHyperionDownload();
    }catch(e){busy=false;fault(e);$('next').disabled=false}
    return;
   }
   try{const st=await api('hyperionDownloadStatus');if(st.status==='downloading')return;if(st.status==='complete'){hyperionDownloadPage=false;persistWizard();render();return}
    busy=true;$('next').disabled=true;$('next').textContent=T('جارٍ استكمال التنزيل...','Resuming download...');
    const productChoices={};for(const id of ids)productChoices[id]=hyperionProductChoices[id];await api('hyperionDownload',{ids,productChoices,bandNumberPrefix:q.prefix!==false,spectralTypePrefix:q.spectralTypePrefix!==false,qualityScreening:hyperionQualityScreening,qualityLevel:hyperionQualityLevel,qualityFilenameStatus:hyperionQualityScreening&&hyperionQualityFilenameStatus,qualityReport:hyperionQualityScreening&&hyperionQualityReport});busy=false;render();pollHyperionDownload();
   }catch(e){busy=false;fault(e);$('next').disabled=false}
   return;
  }
  if(dataType==='hyperspectral'){
   if(!emitDownloadPage){
    if(!ids.length||hyperMetadataOnly)return;
    try{
     const existing=await api('emitDownloadStatus');
     if(existing.status==='downloading'){emitDownloadPage=true;persistWizard();render();pollEmitDownload();return}
     busy=true;hyperScanSerial++;$('next').disabled=true;$('next').textContent=T('جارٍ بدء التنزيل...','Starting download...');
     await api('emitDownload',{ids});busy=false;emitDownloadPage=true;persistWizard();render();pollEmitDownload()
    }
    catch(e){busy=false;fault(e);$('next').disabled=false}
    return;
   }
   try{
    const st=await api('emitDownloadStatus');
    if(st.status==='downloading')return;
    if(st.status==='complete'){emitDownloadPage=false;persistWizard();render();return}
    busy=true;$('next').disabled=true;$('next').textContent=T('جارٍ استكمال التنزيل...','Resuming download...');
    await api('emitDownload',{ids});busy=false;render();pollEmitDownload();
   }catch(e){busy=false;fault(e);$('next').disabled=false}
   return;
  }
  try{
   busy=true;$('next').disabled=true;$('back').disabled=true;$('lang').disabled=true;
   if((q.sensor==='a'||q.provider==='hls')&&!settings.saved&&q.mode!=='meta'){preferences();return}
   if(q.provider==='cdse'&&!settings.cdseSaved&&q.mode!=='meta'){preferences();return}
   if(q.provider==='usgs'&&!settings.usgsSaved&&q.mode!=='meta'){preferences();return}
   if(ids.some(id=>rows.find(r=>r.id===id)?.missing.length)&&(!replaceScenes||(!merge&&qualityLevel==='fast'))&&!confirm(T('بعض الباندات المطلوبة غير متاحة في المشاهد المختارة. هل تريد تنزيل المتاح فقط؟','Some requested bands are missing. Download available files only?')))return;
   await remember('⏱ __LAST_DOWNLOAD__');job=await api('run',{ids,merge,strict,qualityLevel,replace:replaceScenes,envi,rate:0,alternatives,comprehensiveRaster:!!q.comprehensiveRaster});
  }catch(e){fault(e)}finally{busy=false;$('back').disabled=false;$('lang').disabled=false}
  render();return;
 }
}
function preferences(){
 persistWizard();
 const d=$('modal'),ac=settings.providerAccounts||{},ha=ac.hyperion||{};
 const providers=[
  ['enmap','EnMAP / DLR','https://www.enmap.org/data_access/','portal','تسجيل الدخول في بوابة DLR','Sign in on DLR portal'],
  ['prisma','PRISMA / ASI','https://prisma.asi.it/','portal','تسجيل الدخول في بوابة ASI','Sign in on ASI portal'],
  ['desis','DESIS / DLR','https://www.dlr.de/en/eoc/research-transfer/projects-missions/desis/data-access','approval','تسجيل الدخول بعد الموافقة على الوصول العلمي','Sign in after scientific access is approved']
 ];
 const providerHtml=providers.map(([id,name,url,method,arHelp,enHelp])=>{
  const entry=ac[id]||{},saved=!!entry.saved,verified=!!entry.verified;
  const statusText=verified?T('متصل وتم التحقق','Connected & verified'):saved?T('بيانات محفوظة ومشفرة','Credentials saved securely'):T('بوابة خارجية','External portal');
  const statusClass=verified?'connected':saved?'pending':'disconnected';
  return '<section class="account-card"><h3 class="provider-status '+statusClass+'">'+name+' · '+(verified?'✓ ':saved?'◷ ':'— ')+statusText+'</h3><button type="button" class="provider-login" data-provider="'+id+'" data-url="'+url+'">'+T('فتح الموقع الرسمي','Open official website')+' ↗</button><p>'+T(arHelp,enHelp)+'</p></section>';
 }).join('');
 const nasaClass=settings.nasaVerified?'connected':settings.nasaLastTestError?'disconnected':settings.saved?'pending':'disconnected';
 const nasaText=settings.nasaVerified?T('متصل وتم التحقق','Connected & verified'):settings.nasaLastTestError?T('فشل آخر اختبار اتصال؛ الرمز محفوظ','Last connection test failed; token remains saved'):settings.saved?T('الرمز محفوظ ومشفر · يحتاج اختبارًا','Token saved encrypted · test connection'):T('غير متصل','Not connected');
 const cdseUser=settings.cdseUser||'';
 const sharedUsgsUser=settings.usgsUser||ha.username||'';
 const hyperionOK=!!ha.verified&&Number(ha.hyperionDatasetCount||0)>0&&ha.downloadPermission===true;
 const hyperionStatus=hyperionOK?T('متصل · صلاحية التنزيل ممنوحة','Connected · Download permission granted')
  :ha.verified&&ha.downloadPermission===false?T('المصادقة ناجحة · صلاحية التنزيل غير متاحة','Authentication verified · Download permission missing')
  :ha.verified?T('المصادقة ناجحة · راجع مجموعات Hyperion','Authentication verified · Check Hyperion collections')
  :ha.lastTestError?T('فشل آخر اختبار اتصال؛ بيانات الدخول ما زالت محفوظة','Last connection test failed; credentials remain saved')
  :ha.saved?T('بيانات M2M محفوظة · أجرِ اختبار الاتصال','M2M credentials saved · Test connection'):T('غير متصل','Not connected');
 const hyperionClass=hyperionOK?'connected':ha.lastTestError?'disconnected':ha.verified||ha.saved?'pending':'disconnected';
 d.innerHTML=head(T('إعدادات الحسابات ومصادر البيانات','Accounts & data sources'),T('تُحفظ بيانات الاعتماد الحساسة مشفرة باستخدام Windows DPAPI ومربوطة بمستخدم Windows الحالي. لا تُعرض كلمات المرور أو الرموز بعد الحفظ.','Sensitive credentials are encrypted with Windows DPAPI and bound to the current Windows user. Passwords and tokens are never displayed after saving.'))+
 '<p class="path">'+esc(settings.path)+'</p><button id="pick">'+T('تغيير مجلد التحميل','Choose download folder')+'</button>'+
 '<section class="account-card"><h3 id="nasaStatus" class="provider-status '+nasaClass+'">NASA Earthdata · '+(settings.nasaVerified?'✓ ':settings.saved?'◷ ':'— ')+nasaText+'</h3><p>'+T('حساب واحد مشترك لمنتجات ASTER وHLS وEMIT. أدخل رمز Earthdata مرة واحدة؛ لا توجد بطاقة EMIT منفصلة.','One shared Earthdata token for ASTER, HLS and EMIT. Enter it once; there is no separate EMIT account card.')+'</p><a target="_blank" rel="noopener" href="https://urs.earthdata.nasa.gov/profile">'+T('فتح حساب Earthdata وإنشاء رمز','Open Earthdata profile and generate token')+' ↗</a><label>NASA Earthdata User Token</label><input id="token" type="password" autocomplete="off" placeholder="'+(settings.saved?T('الرمز محفوظ مشفرًا؛ اترك الحقل فارغًا للإبقاء عليه','Token saved encrypted; leave blank to keep it'):T('الصق رمز Earthdata','Paste Earthdata token'))+'"><button type="button" id="testNASA">'+T('اختبار الرمز وحفظه','Test token & save')+'</button></section>'+
 '<section class="account-card"><h3>Copernicus Data Space · '+(settings.cdseSaved?'✓':'—')+'</h3><p>'+T('بيانات حساب Copernicus تُحفظ مشفرة وتُستعاد عند تشغيل البرنامج.','Copernicus credentials are encrypted and restored when GeoSat starts.')+'</p><a target="_blank" rel="noopener" href="https://dataspace.copernicus.eu/">Copernicus registration ↗</a><label>Username</label><input id="cdseUser" autocomplete="username" value="'+esc(cdseUser)+'" placeholder="Copernicus username"><label>Password</label><input id="cdsePass" type="password" autocomplete="new-password" placeholder="'+(settings.cdseSaved?T('كلمة المرور محفوظة؛ اترك الحقل فارغًا للإبقاء عليها','Password saved; leave blank to keep it'):T('Copernicus password','Copernicus password'))+'"><button id="forgetCdse">'+T('مسح بيانات Copernicus المحفوظة','Clear saved Copernicus credentials')+'</button></section>'+
 '<section class="account-card"><h3>USGS EarthExplorer / M2M</h3><p>'+T('اسم مستخدم ERS واحد مشترك. كلمة مرور ERS تستخدم مع LandsatLook، ورمز M2M Application Token منفصل لتنزيل Hyperion.','One shared ERS username. The ERS password is used for LandsatLook; a separate M2M Application Token is used for Hyperion.')+'</p><a target="_blank" rel="noopener" href="https://ers.cr.usgs.gov/">USGS ERS profile ↗</a><label>USGS ERS username (shared)</label><input id="usgsUser" autocomplete="username" value="'+esc(sharedUsgsUser)+'" placeholder="USGS ERS username"><label>USGS ERS password — LandsatLook</label><input id="usgsPass" type="password" autocomplete="new-password" placeholder="'+(settings.usgsSaved?T('كلمة المرور محفوظة؛ اترك الحقل فارغًا للإبقاء عليها','Password saved; leave blank to keep it'):T('USGS ERS password','USGS ERS password'))+'"><div class="provider-status '+(settings.usgsSaved?'connected':'disconnected')+'">LandsatLook · '+(settings.usgsSaved?T('بيانات محفوظة','Credentials saved'):T('غير محفوظة','Not saved'))+'</div><label>USGS M2M Application Token — Hyperion</label><input id="hyperionToken" type="password" autocomplete="off" placeholder="'+(ha.hasToken?T('رمز M2M محفوظ مشفرًا؛ اترك الحقل فارغًا للإبقاء عليه','M2M token saved encrypted; leave blank to keep it'):T('الصق رمز M2M الخاص بحساب ERS','Paste the M2M token for this ERS account'))+'"><div id="status_hyperion" class="provider-status '+hyperionClass+'">Hyperion M2M · '+(hyperionOK?'✓ ':ha.saved?'◷ ':'— ')+hyperionStatus+'</div><small>'+T('مجموعات Hyperion المكتشفة: ','Hyperion collections detected: ')+Number(ha.hyperionDatasetCount||0)+' · '+T('صلاحية التنزيل: ','Download permission: ')+(ha.downloadPermission===true?T('ممنوحة','Granted'):ha.downloadPermission===false?T('غير ممنوحة','Not granted'):T('غير معروفة','Unknown'))+'</small><button type="button" id="testHyperion">'+T('اختبار USGS M2M وحفظ الرمز','Test USGS M2M & save token')+'</button><div class="row"><button id="forgetUsgs">'+T('مسح بيانات LandsatLook المحفوظة','Clear saved LandsatLook credentials')+'</button><button id="forgetHyperion">'+T('مسح رمز Hyperion M2M','Clear Hyperion M2M token')+'</button></div></section>'+
 '<h2>'+T('حسابات Hyperspectral الأخرى','Other hyperspectral portals')+'</h2>'+providerHtml+
 '<div class="row"><button id="forgetAccounts">'+T('مسح حسابات بوابات Hyperspectral','Clear hyperspectral portal credentials')+'</button><button id="forget">'+T('حذف رمز Earthdata','Forget Earthdata token')+'</button><button id="save" class="primary">'+T('حفظ وإغلاق','Save & close')+'</button></div><p id="note" role="status" aria-live="polite"></p><div id="emitResults" class="provider-results" aria-live="polite"></div>';
 d.innerHTML='<button type="button" id="closeSettings" class="modal-close" aria-label="Close settings">×</button>'+d.innerHTML;
 if(!d.open)d.showModal();
 $('closeSettings').onclick=()=>{persistWizard();d.close()};
 const update=async p=>{try{settings=await api('settings',p);if(dataType==='hyperspectral')rows.forEach(r=>delete r.preflight);persistWizard();d.close();render()}catch(e){$('note').textContent=T('تعذّر الحفظ. تأكد من تشغيل البرنامج على Windows.','Could not save. Make sure GeoSat is running on Windows.')+(e?.message?' '+e.message:'')}};
 $('save').onclick=()=>{const providerAccounts={hyperion:{username:$('usgsUser').value||'',token:$('hyperionToken').value||''}};update({token:$('token').value,cdseUser:$('cdseUser').value,cdsePass:$('cdsePass').value,usgsUser:$('usgsUser').value,usgsPass:$('usgsPass').value,providerAccounts})};
 d.querySelectorAll('.provider-login').forEach(btn=>btn.onclick=async()=>{try{await api('openMapUrl',{url:btn.dataset.url});$('note').textContent=T('تم فتح الموقع الرسمي. أكمل تسجيل الدخول ثم ارجع إلى GeoSat.','Official site opened. Complete sign-in, then return to GeoSat.')}catch(e){$('note').textContent=T('تعذر فتح الموقع الرسمي.','Could not open the official site.')}});
 $('testNASA').onclick=async()=>{const note=$('note');note.textContent=T('جارٍ اختبار رمز NASA وتجديده...','Testing and renewing NASA token...');try{const r=await api('testNasaToken',{token:$('token').value});settings=await api('settings',{});const st=$('nasaStatus');if(st){st.textContent='NASA Earthdata · ✓ '+T('متصل وتم التحقق','Connected & verified');st.className='provider-status connected'}note.textContent=T('تم التحقق من NASA وتجديد الرمز وحفظه. الصلاحية: ','NASA token verified, renewed and saved. Expiration: ')+(r.expiration||'—')}catch(e){try{settings=await api('settings',{});const st=$('nasaStatus');if(st){st.textContent='NASA Earthdata · ! '+T('فشل اختبار الاتصال؛ الرمز لم يُحذف','Connection test failed; token was not deleted');st.className='provider-status disconnected'}}catch(_){}note.textContent=T('فشل اختبار NASA: ','NASA test failed: ')+(e?.message||String(e))+' · '+T('لم يتم إظهار الرمز في الرسالة.','The token was not exposed in the error message.')}};
 $('testHyperion').onclick=async()=>{const note=$('note');note.textContent=T('جارٍ الاتصال بواجهة USGS M2M...','Connecting to USGS M2M...');try{const r=await api('testHyperionM2M',{username:$('usgsUser').value,token:$('hyperionToken').value});settings=await api('settings',{});const aliases=(r.hyperionDatasetAliases||[]).join(', ')||'—';const ok=!!r.connected&&r.hyperionDatasets?.length>0&&r.downloadPermission===true;const st=$('status_hyperion');if(st){st.textContent='Hyperion M2M · '+(ok?'✓ ':'◷ ')+(ok?T('متصل · صلاحية التنزيل ممنوحة','Connected · Download permission granted'):r.downloadPermission===false?T('المصادقة ناجحة · صلاحية التنزيل غير متاحة','Authentication verified · Download permission missing'):T('المصادقة ناجحة · راجع مجموعات Hyperion','Authentication verified · Check Hyperion collections'));st.className='provider-status '+(ok?'connected':'pending')}note.textContent=T('تم التحقق من USGS M2M. مجموعات البيانات: ','USGS M2M authentication verified. Dataset collections: ')+r.datasetCount+' · '+T('مجموعات Hyperion: ','Hyperion datasets: ')+r.hyperionDatasets.length+' · '+T('صلاحية التنزيل: ','Download permission: ')+(r.downloadPermission?T('ممنوحة','granted'):T('غير ممنوحة','not granted'))+' · '+T('المعرفات: ','Aliases: ')+aliases}catch(e){try{settings=await api('settings',{});const st=$('status_hyperion');if(st){st.textContent='Hyperion M2M · ! '+T('فشل اختبار الاتصال؛ بيانات الدخول ما زالت محفوظة','Connection test failed; credentials remain saved');st.className='provider-status disconnected'}}catch(_){}note.textContent=T('فشل اتصال USGS M2M. ','USGS M2M connection failed. ')+(e?.message||String(e))}};
 $('forgetAccounts').onclick=()=>update({forgetAccounts:true});$('forgetCdse').onclick=()=>update({forgetCdse:true});$('forgetUsgs').onclick=()=>update({forgetUsgs:true});$('forgetHyperion').onclick=()=>update({forgetHyperion:true});$('forget').onclick=()=>update({forget:true});$('pick').onclick=()=>update({pick:true});
}
$('settings').onclick=preferences
$('lang').onclick=async()=>{ar=!ar;$('mapPanel').hidden=true;clearWarn();await api('settings',{lang:T('ar','en')});persistWizard();render()}
api('settings').then(s=>{settings=s;document.body.classList.toggle('dark',!!s.dark);ar=s.lang==='ar';if(region){const l=L.geoJSON(region,{style}).addTo(drawing);map.fitBounds(l.getBounds(),{padding:[65,65],maxZoom:14})}render()}).catch(fault)
setInterval(async()=>{try{let j=await api('status');if(j.path && !job && j.busy){job=j;step=3;render()}else if(job?.busy&&j.path){job=j;progress()}}catch(e){if(job?.busy)fault(e)}},1400)

const grips=L.layerGroup().addTo(map)
function editable(){
 grips.clearLayers()
 if(step!==1||region?.type!=='Polygon'||region.coordinates.length!==1)return
 const ring=region.coordinates[0]
 if(ring.length!==5||[0,1].some(i=>new Set(ring.map(pt=>pt[i])).size!==2)){
 if(ring.length<180)ring.slice(0,-1).forEach(([x,y],i)=>{
 let marker=L.marker([y,x],{draggable:true,icon:L.divIcon({className:'grip',iconSize:[14,14]})}).addTo(grips)
 marker.on('dragend',()=>{const g=structuredClone(region),p=marker.getLatLng();g.coordinates[0][i]=[p.lng,p.lat];if(!i)g.coordinates[0][ring.length-1]=[p.lng,p.lat];area(g,false)})
 });return
 }
 if(ring.length!==5||[0,1].some(i=>new Set(ring.map(pt=>pt[i])).size!==2))return
 const bounds=L.geoJSON(region).getBounds()
 let w=bounds.getWest(),e=bounds.getEast(),n=bounds.getNorth(),s=bounds.getSouth()
 mapBadge(T('اسحب الأطراف لتغيير الحجم أو المركز للنقل','Drag edges to resize or center to move'),true)
 const coords=()=>[[n,w],[n,(w+e)/2],[n,e],[(n+s)/2,e],[s,e],[s,(w+e)/2],[s,w],[(n+s)/2,w],[(n+s)/2,(w+e)/2]]
 const pins=coords().map((pt,i)=>{
 let pin=L.marker(pt,{draggable:true,autoPan:true,icon:L.divIcon({className:'grip',iconSize:[16,16],html:i===8?'✥':''})}).addTo(grips)
 pin.on('drag',()=>{
 let {lat,lng}=pin.getLatLng()
 if(i===8){let dx=lng-(w+e)/2,dy=lat-(n+s)/2;w+=dx;e+=dx;n+=dy;s+=dy}
 else{
 if([0,6,7].includes(i))w=Math.min(e-1e-6,lng)
 if([2,3,4].includes(i))e=Math.max(w+1e-6,lng)
 if(i<3)n=Math.max(s+1e-6,lat)
 if([4,5,6].includes(i))s=Math.min(n-1e-6,lat)
 }
 drawing.clearLayers();L.rectangle([[s,w],[n,e]],style).addTo(drawing)
 coords().forEach((v,j)=>{if(i!==j)pins[j].setLatLng(v)})
 ;[w,s,e,n].forEach((v,j)=>$('c'+j).value=boundaryFormat==='decimal'?v.toFixed(7):formatDMS(v,j%2?'lat':'lon',5))
 })
 pin.on('dragend',()=>area(L.rectangle([[s,w],[n,e]]).toGeoJSON(8).geometry,false))
 return pin})
}
document.addEventListener('click',e=>{
 let a=e.target.closest('a[href^="https://"]')
 if(a){e.preventDefault();api('link',{url:a.href}).catch(fault)}
})

let rate=0,envi='',past=[],future=[],rewind=false,restoreIds=[]
const popup=$('modal')
function closeUI(){popup.classList.remove('large');popup.close()}
popup.addEventListener('close',()=>{if(!popup.open)popup.classList.remove('large')})
function remember(name){return api('saveProject',{name,q,area:region,ids:step>=3?ids:[],merge,strict,qualityLevel,replace:replaceScenes,envi,rate:0,alternatives,preflight:preflightMode,probeLimit,lineSpeed})}
async function resumeJob(id){
 try{const j=await api('resumeJob',{id});if(popup.open)closeUI();job=j;step=3;render()}
 catch(e){if(popup.open)closeUI();fault(e);if(['NASA','usgs_auth','cdse_auth'].includes(e.message))preferences()}
}
$('jobs').onclick=async()=>{
 try{const items=await api('jobs'), labels={running:T('جارٍ التنفيذ','Running'),interrupted:T('متوقف بسبب إغلاق سابق','Interrupted'),pending:T('بانتظار البدء','Pending'),failed:T('توجد أخطاء','Failed'),stopped:T('متوقف','Stopped'),warning:T('مكتمل مع تنبيه','Completed with warning'),complete:T('مكتمل','Completed')};
 popup.innerHTML='<button type="button" id="exit" class="modal-close" aria-label="'+T('إغلاق','Close')+'">×</button><h1>'+T('سجل التحميلات','Download history')+'</h1><p>'+T('الاستكمال يعيد استخدام الملفات السليمة والأجزاء القابلة للاستئناف، ويحفظ المحاولة في مجلد جديد دون تغيير المخرجات السابقة.','Resume reuses verified cache files and resumable partials; the new attempt uses a separate output folder.')+'</p>'+(items.length?items.map((j,i)=>'<div class="scene"><b>'+esc(j.product||j.sensor)+' · '+esc(labels[j.status]||j.status)+'</b><p class="tiny">'+esc(new Date(j.created).toLocaleString(ar?'ar-EG':'en-US'))+' · '+j.scenes+' '+T('مشاهد','scenes')+' · '+T('محاولات ','Attempts ')+j.attempts+'</p><p class="path">'+esc(j.path)+'</p>'+(j.status!=='complete'?'<button class="wide" id="resume'+i+'">'+T('استكمال / إعادة محاولة','Resume / retry')+'</button>':'')+'</div>').join(''): '<p>'+T('لا توجد مهام محفوظة بعد.','No saved downloads yet.')+'</p>');
 popup.showModal();$('exit').onclick=closeUI;items.forEach((j,i)=>{if($('resume'+i))$('resume'+i).onclick=()=>resumeJob(j.id)})
 }catch(e){fault(e)}
}
$('projects').onclick=async()=>{
 const items=await api('projects')
 const sensorNames={s2:'Sentinel-2',l:T('لاندسات','Landsat'),a:'ASTER',s1:'Sentinel-1',mx:T('صور قديمة','Legacy imagery')};
 const providerNames={usgs:'USGS LandsatLook',pc:'Microsoft Planetary Computer',aws:'AWS Earth Search',hls:'NASA HLS',cdse:'Copernicus Data Space',nasa:'NASA Earthdata'};
 const productNames={l1:T('المجموعة 2 · المستوى الأول','Collection 2 Level-1'),l2:T('المجموعة 2 · المستوى الثاني','Collection 2 Level-2'),mss:'MSS Level-1',hls:'HLS v2.0',l2a:'Level-2A',l1c:'Level-1C',c1:'Collection 1',AST_L1T:'ASTER L1T',AST_07XT:'ASTER AST_07XT',AST_07:'ASTER AST_07',AST_09T:'ASTER AST_09T',AST_05:'ASTER AST_05'};
 const projectCards=items.map((v,i)=>{
  const pq=v.q||{};
  const displayProjectName=['⏱ آخر تحميل','⏱ Last download','⏱ __LAST_DOWNLOAD__'].includes(v.name)?'⏱ '+T('آخر تحميل','Last download'):v.name;
  const meta=[sensorNames[pq.sensor]||pq.sensor||'—',providerNames[pq.provider]||pq.provider||'—',productNames[pq.product]||pq.product||'—'].filter(Boolean).join(' · ');
  const date=pq.start?new Date(pq.start+'T00:00:00').toLocaleDateString(ar?'ar-EG':'en-US',{year:'numeric',month:'short',day:'numeric'}):'—';
  return '<button class="wide project-entry" id="proj'+i+'"><span class="project-name" dir="auto">'+esc(displayProjectName)+'</span><small class="project-meta" dir="'+(ar?'rtl':'ltr')+'">'+esc(meta)+' · '+esc(date)+'</small></button>';
 }).join('');
 popup.innerHTML='<button type="button" id="exit" class="modal-close" aria-label="'+T('إغلاق','Close')+'">×</button><h1>'+T('المشاريع','Projects')+'</h1><p>'+T('استعادة الحدود والإعدادات والاختيار عند البحث. يُعاد استخدام ملفات التحميل المتحقق منها.','Restore area and settings. Search again to match saved scenes and reuse verified files.')+'</p><div class="row"><input id="title" maxlength="70" placeholder="'+T('اسم المشروع','Project name')+'"><button id="saveNow">'+T('حفظ','Save')+'</button></div><div class="project-list">'+(projectCards||'<p>'+T('لا توجد مشروعات محفوظة بعد.','No saved projects yet.')+'</p>')+'</div>';
 popup.showModal();$('exit').onclick=closeUI;$('saveNow').disabled=!region;
 $('saveNow').onclick=async()=>{if($('title').value.trim()){await remember($('title').value.trim());closeUI()}};
 items.forEach((v,i)=>$('proj'+i).onclick=()=>{closeUI();q={prefix:true,aux:false,...v.q};merge=!!v.merge;qualityLevel=v.qualityLevel||(v.strict?'strict':'disabled');strict=qualityLevel==='strict';replaceScenes=v.replace;envi=v.envi;rate=0;alternatives=v.alternatives||10;preflightMode=v.preflight||'headers';probeLimit=v.probeLimit||24;lineSpeed=v.lineSpeed||20;step=1;area(v.area);restoreIds=v.ids});
}
$('night').onclick=async()=>{let dark=document.body.classList.toggle('dark');await api('settings',{dark})}
L.control.scale({imperial:false,position:'bottomleft'}).addTo(map)
new ResizeObserver(()=>document.querySelector('.map-viewport').style.setProperty('--map-panel-top',($('tools').getBoundingClientRect().height+24)+'px')).observe($('tools'));
map.on('mousemove',e=>displayCoord(e.latlng));
map.on('moveend',()=>displayCoord(map.getCenter()));
$('coordinateFormat').onclick=()=>{coordinateFormat=coordinateFormat==='dms'?'decimal':'dms';updateMapStatus();persistWizard()};
function geometryTools(){
 $('card').insertAdjacentHTML('afterbegin','<details><summary>'+T('أدوات الرسم والحفظ','Drawing & export')+'</summary><div class="row"><button id="undo">↶</button><button id="redo">↷</button><button id="export">GeoJSON ↓</button></div><label>'+T('حول مركز الخريطة • كم','Around map center · km')+'</label><div class="row"><input type="number" id="km" min=".01" max="500" value="5"><button id="circ">'+T('دائرة • نصف القطر','Circle radius')+'</button><button id="square">'+T('مربع • الضلع','Square side')+'</button></div><button id="big">'+T('ملء الشاشة','Fullscreen')+'</button></details>')
 $('undo').disabled=!past.length;$('redo').disabled=!future.length
 function move(a,b){if(region)b.push(region);rewind=true;area(a.pop(),false);rewind=false}
 $('undo').onclick=()=>move(past,future);$('redo').onclick=()=>move(future,past)
 $('export').disabled=!region;$('export').onclick=()=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(region)],{type:'application/geo+json'}));a.download='StudyArea.geojson';a.click()}
 $('big').onclick=()=>document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen()
 function make(circle){const d=$('km').valueAsNumber;if(!(d>0&&d<=500))return
 const c=map.getCenter(),dy=d/111.195,dx=dy/Math.cos(c.lat*Math.PI/180)
 if(circle)area(L.polygon(Array.from({length:64},(_,i)=>[c.lat+dy*Math.sin(i*Math.PI/32),c.lng+dx*Math.cos(i*Math.PI/32)])).toGeoJSON(8).geometry)
 else area(L.rectangle([[c.lat-dy/2,c.lng-dx/2],[c.lat+dy/2,c.lng+dx/2]]).toGeoJSON(8).geometry)}
 $('circ').onclick=()=>make(true);$('square').onclick=()=>make(false)
}
function compareImages(){
 const list=rows.filter(r=>r.bands.length)
 if(!list.length)return
 popup.classList.add('large')
 const pick=list.map((r,i)=>'<option value="'+i+'">'+esc(r.date+' · '+r.id)+'</option>').join('')
 popup.innerHTML='<button type="button" id="exit" class="modal-close" aria-label="'+T('إغلاق','Close')+'">×</button><b> '+T('معاينة داخل حدود الدراسة','Study area preview')+'</b><p>'+T('تُنزل الباندات المختارة بالكامل مرة واحدة وتُحفظ محليًا. العرض بتمديد تباين 2–98% لكل قناة.','Downloads selected files in full and caches them. Each channel uses a 2–98% stretch.')+'</p><div class="row"><select id="pickA">'+pick+'</select><select id="pickB">'+pick+'</select></div><div class="row" dir="ltr"><select id="preset"></select><select id="red"></select><select id="green"></select><select id="blue"></select></div><div class="row"><button id="viewA">'+T('عرض الأول','View first')+'</button><button id="both">'+T('مقارنة بالسحب','Swipe comparison')+'</button><select id="zoom"><option>1</option><option>2</option><option>4</option></select></div><p id="reason"></p><input type="range" min="0" max="100" id="split" dir="ltr" hidden><div id="viewer" dir="ltr"><div id="stage"><img id="one"><img id="two"></div></div><canvas width="640" height="75" id="hist"></canvas>'
 popup.showModal();$('exit').onclick=closeUI
 $('pickA').value=Math.max(0,list.findIndex(r=>ids.includes(r.id)));$('pickB').value=(+$('pickA').value+1)%list.length
 const colors=['red','green','blue']
 function presets(){
 let bands=list[+$('pickA').value].bands
 const opts=bands.map(n=>'<option>'+esc(n)+'</option>').join('')
 colors.forEach(c=>$(c).innerHTML=opts)
 const groups=[['red','green','blue'],['swir22','swir16','red'],['swir22','nir08','red'],['swir16','nir','blue'],['B04','B03','B02'],['B03N','B02','B01'],['B04','B06','B08'],['B07','B04','B02'],['B09','B08','B07'],['visual','visual','visual']].filter(g=>g.every(n=>bands.includes(n)))
 $('preset').innerHTML=groups.map(g=>'<option>'+esc(g.join('/'))+'</option>').join('')+bands.map(n=>'<option>'+esc(n)+'</option>').join('')
 $('preset').onchange=()=>{const g=$('preset').value.split('/');colors.forEach((c,i)=>$(c).value=g[i]||g[0])};$('preset').onchange()
 }
 $('pickA').onchange=presets;presets()
 $('zoom').onchange=()=>$('stage').style.width=(+$('zoom').value*100)+'%'
 $('split').oninput=()=>$('two').style.clipPath='inset(0 0 0 '+$('split').value+'%)'
 async function show(pair){
 const channels=colors.map(c=>$(c).value),a=list[+$('pickA').value],b=list[+$('pickB').value]
 $('viewA').disabled=$('both').disabled=true;$('reason').textContent=T('جارٍ تجهيز المعاينة…','Preparing…')
 try{
 let x=await api('image',{id:a.id,channels}),y=pair?await api('image',{id:b.id,channels}):null
 if(!$('one'))return
 $('one').src=x.image;$('two').hidden=$('split').hidden=!pair;if(pair){$('two').src=y.image;$('split').oninput()}
 const ctx=$('hist').getContext('2d');ctx.clearRect(0,0,640,75)
 x.hist.forEach((v,i)=>{ctx.strokeStyle=colors[i];ctx.beginPath();v.forEach((n,j)=>ctx.lineTo(j*10,74-n*70/Math.max(...v)));ctx.stroke()})
 $('reason').textContent=channels.join(' / ')+' · Histogram A'
 }catch(e){if($('reason'))$('reason').textContent=T('تعذّرت المعاينة. تحقق من توافق الباندات واتصال المصدر ورمز NASA عند الحاجة.','Check matching bands, connectivity and NASA access.')}
 finally{if($('viewA'))$('viewA').disabled=$('both').disabled=false}
 }
 $('viewA').onclick=()=>show(false);$('both').onclick=()=>show(true)
}
function moreTools(){
 $('big').insertAdjacentHTML('afterend','<div class="row"><button id="zipS">SHP ↓</button><button id="kml">KML ↓</button></div><div class="row"><input id="dist" type="number" value="500"><button id="buf">Buffer (m)</button></div><label>UTM · Zone / E / N</label><div dir="ltr" class="row"><input id="zone" type="number" value="36"><select id="hem"><option>N</option><option>S</option></select></div><div class="row" dir="ltr"><input id="east" placeholder="Easting"><input id="north" placeholder="Northing"></div><button id="utm">'+T('انتقال للموقع','Go to point')+'</button><label>DMS · E / N</label><div class="row" dir="ltr"><input id="dx" placeholder="34 12 10"><input id="dy" placeholder="25 29 20"></div><button id="dms">'+T('انتقال للموقع','Go to point')+'</button>')
 for(let id of ['buf','kml','zipS'])$(id).disabled=!region
 $('buf').onclick=async()=>{try{area(await api('geometry',{type:'buffer',area:region,meters:$('dist').valueAsNumber}))}catch(e){fault(e)}}
 for(let id of ['zipS','kml'])$(id).onclick=async()=>{try{
 const z=await api('geometry',{area:region,type:id==='kml'?'kml':'shp'});let link=document.createElement('a')
 link.href='data:application/octet-stream;base64,'+z.data;link.download='AOI.'+(id==='kml'?'kml':'zip');link.click()
 }catch(e){fault(e)}}
 $('utm').onclick=async()=>{try{const z=await api('geometry',{type:'utm',zone:$('zone').value,x:$('east').value,y:$('north').value,south:$('hem').value==='S'});map.setView([z.lat,z.lon],13)}catch(e){fault(e)}}
 $('dms').onclick=()=>{try{map.setView([parseDMS($('dy').value,'lat'),parseDMS($('dx').value,'lon')],13)}catch(e){fault(Error('area'))}}
}
