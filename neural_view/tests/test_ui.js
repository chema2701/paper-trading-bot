'use strict';
// SOFTWARE ONLY: an in-memory DOM, deterministic invented fixture values, no browser.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync('neural_view/static/index.html','utf8'),ids=new Map(),created=[];
let document;
class Node{
  constructor(tag,id=''){this.tag=tag;this.children=[];this._text='';this._id='';this.id=id;this.hidden=false;this.value='';this.dataset={};this.attrs={};this.events={};this.className='';this.classList={add(){},remove(){},toggle(){}};created.push(this);}
  set id(id){this._id=id;if(id)ids.set(id,this);}get id(){return this._id;}
  set textContent(v){this._text=String(v);this.children=[];}get textContent(){return this._text+this.children.map(c=>c.textContent??String(c)).join('');}
  append(...nodes){for(const n of nodes){if(n?.tag==='#fragment')this.children.push(...n.children);else this.children.push(n);}}
  replaceChildren(...nodes){this._text='';this.children=[];this.append(...nodes);}
  replaceWith(other){if(this.id)ids.set(this.id,other);}
  setAttribute(k,v){this.attrs[k]=v;if(k==='hidden')this.hidden=true;}
  removeAttribute(k){delete this.attrs[k];if(k==='hidden')this.hidden=false;}
  toggleAttribute(k,force){force?this.setAttribute(k,''):this.removeAttribute(k);}
  addEventListener(kind,fn){this.events[kind]=fn;}
  click(){this.events.click?.({target:this,preventDefault(){}});}
  focus(){document.activeElement=this;}scrollIntoView(){}
}
for(const match of html.matchAll(/\bid="([^"]+)"/g)){assert(!ids.has(match[1]),'duplicate HTML id');new Node('div',match[1]);}
const get=id=>ids.get(id)||null;
const nav=['markets','neural','model','portfolio','activity'].map(view=>{const n=new Node('button');n.dataset.view=view;return n;});
const control=new Node('section');
document={hidden:false,activeElement:null,getElementById:get,createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t),createDocumentFragment:()=>new Node('#fragment'),addEventListener(){},
  querySelector:q=>q==='.control-bar'?control:nav.find(n=>q.includes('"'+n.dataset.view+'"')),
  querySelectorAll:q=>q==='[data-view]'?nav:q==='.view'?nav.map(n=>get('view-'+n.dataset.view)):q==='[data-period]'?[]:q==='[data-prediction-symbol]'?created.filter(n=>n.dataset.predictionSymbol):[]};
const requests=[];let reduced=false,tests=0;
const context=vm.createContext({document,console,Intl,Date,Number,Math,JSON,performance:{now:()=>0},matchMedia:q=>({matches:q.includes('reduced-motion')?reduced:false}),setInterval:()=>0,
  fetch:async path=>{requests.push(path);assert(path.startsWith('/api/'),'only local API allowed');return {ok:true,status:200,json:async()=>({bars:[],available:false,reason:'fixture, sin histórico'})};}});
let app=fs.readFileSync('neural_view/static/app.js','utf8');
const boot="(async()=>{try{const result=await api('/api/session');csrf=result.csrf;await poll();}catch{showLogin();}})();";
assert(app.includes(boot));vm.runInContext(app.replace(boot,''),context);
vm.runInContext(fs.readFileSync('neural_view/static/neural.js','utf8'),context);
function network(target,bias){return {label:target,sizes:[15,16,8,1],layers:[{weights:Array.from({length:15},()=>Array(16).fill(bias)),biases:Array(16).fill(bias)},
  {weights:Array.from({length:16},()=>Array(8).fill(bias)),biases:Array(8).fill(bias)},
  {weights:Array.from({length:8},()=>[bias]),biases:[bias]}],calibration:{coefficient:bias,intercept:bias}};}
const p={symbol:'AAPL',timestamp:'2026-11-09T15:30:00Z',signal_time:'2026-11-09T15:31:00Z',issued_at:'2026-11-09T15:31:03Z',input_available_at:'2026-11-09T15:31:02Z',valid_until:'2026-11-09T15:32:00Z',forecast_end:'2026-11-09T15:36:00Z',p_up_5m:.55,p_net:.09};
const trace={original:Array(15).fill(.1),scaled:Array(15).fill(.2),targets:{}};
for(const [target,raw,calibrated] of [['up_5m',.6,.55],['net_positive',.07,.09]])trace.targets[target]={layers:[{z:Array(16).fill(.3),a:Array(16).fill(.3)},{z:Array(8).fill(.4),a:Array(8).fill(.4)},{z:[.5],a:[raw]}],raw,logit:.1,calibrated,verified:true};
const blank={status:'absent',reason:'SPY es referencia.',prediction:null,trace:null,outcome:null};
const sample={status:'pending',reason:'Software fixture',prediction:p,trace,outcome:null,rule_score:72,rule_date:'2026-11-06'};
const n={model:{version:'SOFTWARE FIXTURE',model_sha256:'a'.repeat(64),contract_sha256:'b'.repeat(64),costs:{spread_bps:8,slippage_bps_per_side:2,fee_bps_per_side:.5},
  networks:{up_5m:network('Subida 5m',.3),net_positive:network('Neto positivo',1.06)},features:Array.from({length:15},(_,i)=>({name:'feature_'+i,label:'Variable '+(i+1),unit:'adimensional',explanation:'Solo fixture de software',formula:'x',mean:.04,scale:.02,reference:i===9}))},
  samples:{AAPL:sample,SPY:blank},alternatives:{AAPL:[{...sample,status:'evaluated',outcome:{status:'evaluated',up_5m:1,net_positive:0,net_return:-.001,future_return_5m:.0003,observed_at:'2026-11-09T15:38:00Z'}}]},
  capture:{available:true,cut:'2026-11-09T15:40:00Z',journal_head:'c'.repeat(64),exploratory:true}};
const fixture={neural_explorer:n,server_time:'2026-11-11T12:00:00Z',origin:'historical',stale:true,observed_at:n.capture.cut,source:'SOFTWARE FIXTURE',error:null,
  ranking:[],universe:['AAPL','SPY'],counts:{candidato:0},market:null,finance:{verified:false,reason:'Sin cartera de prueba'},events:[],risk:{pending_limits:Array(7).fill('pendiente')},
  refresh:{enabled:false,in_progress:false,source_origin:'historical',interval_seconds:60},
  model_observation:{mode:'verified_capture_consultation',model_family:'mlp',model_version:n.model.version,model_sha256:n.model.model_sha256,costs:n.model.costs,
    metadata:{market:{is_open:false},last_request_status:null},summary:{loaded:true,registered:2,pending:1,evaluated:1,missing:0,scores:{}},rows:[{symbol:'AAPL',prediction:{...p,outcome:{status:'pending'},stale:true}},{symbol:'SPY',status:'reference',prediction:null}],recent_outcomes:[],cadence:'Captura fija'}};
context.fixture=fixture;get('decision-filter').value='all';
function run(code){return vm.runInContext(code,context);}
function check(name,fn){fn();tests++;console.log('ok '+name);}
run("state=fixture;connected=true;csrf='test';render();");
check('full dashboard renders independent capture tab',()=>{assert.equal(get('page-title').textContent,'Red neuronal');assert.equal(get('nn-probability').textContent,'55.00%');assert(control.hidden);assert(get('start').disabled);assert(get('nn-capture').textContent.includes('Antecedente exploratorio'));});
check('actual stages stay distinct, no shared hidden network',()=>{const stages=get('nn-network').children;assert.equal(stages.length,6);assert.equal(stages[0].children[1].children.length,15);assert.equal(stages[2].children[1].children.length,16);assert.equal(stages[3].children[1].children.length,8);assert(stages[4].textContent.includes('sin calibrar'));assert(stages[5].textContent.includes('Platt'));});
check('target change switches output, calibration and weights',()=>{get('nn-target').value='net_positive';get('nn-target').events.change();assert.equal(get('nn-probability').textContent,'9.00%');run("nnChoose({kind:'calibration'},'calibration');");assert(get('nn-inspect').textContent.includes('7.00%'));assert(get('nn-inspect').textContent.includes('1.06'));});
check('neuron inspection uses trace and incoming weights without requests',()=>{const before=requests.length;run("nnChoose({kind:'layer',layer:0,index:2},'layer0');");const text=get('nn-inspect').textContent;assert(text.includes('neurona 3'));assert(text.includes('1.06'));assert(text.includes('0.3'));assert.equal(requests.length,before);});
check('original and scaled inputs differ with units and date',()=>{const first=get('nn-features').children[0].textContent;assert(first.includes('0.1'));assert(first.includes('0.2'));assert(first.includes('adimensional'));assert(get('nn-input-date').textContent.includes('2026'));});
check('real registered result can be selected independently of probability',()=>{get('nn-forecast').value='1';get('nn-forecast').events.change();assert.equal(get('nn-state').textContent,'EVALUADO');assert(get('nn-outcome').textContent.includes('no ocurrió'));assert(get('nn-outcome').textContent.includes('no es beneficio'));});
check('SPY reference and absent values never become zero',()=>{get('nn-asset').value='SPY';get('nn-asset').events.change();assert.equal(get('nn-state').textContent,'AUSENTE');assert.equal(get('nn-probability').textContent,'—');assert(get('nn-reason').textContent.includes('referencia'));assert(get('nn-features').textContent.includes('Desconocido'));assert(!get('nn-features').textContent.includes('0.00'));});
check('pending, missing and invalid never manufacture outcomes',()=>{get('nn-asset').value='AAPL';get('nn-asset').events.change();for(const status of ['pending','missing','invalid']){sample.status=status;sample.outcome=null;run('nnRenderSelection();');assert(!get('nn-outcome').textContent.includes('El evento ocurrió'));assert.equal(get('nn-state').textContent,({pending:'PENDIENTE',missing:'AUSENTE',invalid:'INVÁLIDO'})[status]);if(status==='invalid')assert.equal(get('nn-probability').textContent,'—');}sample.status='pending';});
check('rule score remains independent and capture is expired',()=>{run('nnRenderSelection();');assert(get('nn-rule-score').textContent.includes('72'));assert.equal(get('nn-probability').textContent,'9.00%');assert(get('nn-expiry').textContent.includes('caducados'));assert(get('nn-rule-note').textContent.includes('no es una probabilidad'));});
check('tab, asset, target, stage and neuron navigation never requests market',()=>{const before=requests.length;for(let i=0;i<4;i++){nav.find(b=>b.dataset.view==='markets').click();nav.find(b=>b.dataset.view==='neural').click();get('nn-asset').events.change();get('nn-target').events.change();get('nn-stage').value='layer1';get('nn-stage').events.change();get('nn-node-layer-1-7').click();}assert.equal(requests.length,before);});
check('mobile uses one stage and reduced motion is honored',()=>{const css=fs.readFileSync('neural_view/static/neural.css','utf8');assert(css.includes('.nn-stage:not(.stage-current){display:none}'));assert(css.includes('prefers-reduced-motion:reduce'));assert(css.includes('overflow-x:auto;max-width:100%'));assert.equal(get('nn-network').children.filter(n=>n.className.includes('stage-current')).length,1);reduced=true;get('nn-features').children[0].click();});
check('logout clears cached prediction and neuron details',()=>{run('showLogin();');assert.equal(get('nn-probability').textContent,'');assert.equal(get('nn-network').children.length,0);assert.equal(get('nn-inspect').textContent,'');assert.equal(run('nnData'),null);});
check('all resources and scripts are local with no random animation',()=>{assert(!/https?:\/\//.test(html));const js=fs.readFileSync('neural_view/static/neural.js','utf8');assert(!/fetch\s*\(|Math\.random|setInterval/.test(js));});
console.log(JSON.stringify({software_only:true,tests,passed:tests,local_cache_reads:requests.length,market_requests:0,visual_approval:false}));
