'use strict';
// DOM logic only. This is NOT a browser/visual/mobile approval.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync('integrated/static/index.html','utf8');
const ids=new Map(),views=[],nav=[],controls=[],ranges=[],calls=[];const alpacaControls={hidden:false};
class Node{
 constructor(tag='div',id=''){this.tag=tag;this.id=id;this.textContent='';this.children=[];this.dataset={};this.hidden=false;this.value='';this.disabled=false;this.events={};this.options=this.children;this.classList={toggle:(name,value)=>{this[name]=value;}};}
 append(...nodes){this.children.push(...nodes);}
 replaceChildren(...nodes){this.children.length=0;this.children.push(...nodes);}
 addEventListener(name,fn){this.events[name]=fn;}
 removeAttribute(name){delete this[name];}
 setAttribute(name,value){this[name]=String(value);}
 showModal(){this.open=true;}
 close(){this.open=false;}
}
for(const match of html.matchAll(/<([a-z][a-z0-9]*)\b[^>]*\bid="([^"]+)"[^>]*>/g)){const n=new Node(match[1],match[2]);ids.set(n.id,n);if(n.id.startsWith('view-'))views.push(n);}
for(const match of html.matchAll(/data-view="([^"]+)"/g)){const n=new Node('button');n.dataset.view=match[1];nav.push(n);}
for(const match of html.matchAll(/data-action="([^"]+)"/g)){const n=new Node('button');n.dataset.action=match[1];controls.push(n);}
for(const match of html.matchAll(/data-range="([^"]+)"/g)){const n=new Node('button');n.dataset.range=match[1];ranges.push(n);}
const state={profile:{version:'paper-cash-10-v1',max_positions:10,per_entry_usd:'10'},policy:{authorized:true,version:'test',reason:'synthetic'},can_start:true,operations:{entries_enabled:false,running:false,last_error:null},
 environment:'software_test_fixture',preflight:[],finance:null,execution:null,observation:{model_observation:{enabled:false,metadata:{},rows:[{symbol:'AAPL',status:'awaiting_closed_bars',prediction:null}]}},
 archive:null,neural_explorer:null,activity:[],learning:{state:'recopilando',active_model:'frozen'},last_cycle:null};
const document={documentElement:{dataset:{}},getElementById:id=>{assert(ids.has(id),'Unknown HTML id '+id);return ids.get(id);},createElement:tag=>new Node(tag),createElementNS:(_,tag)=>new Node(tag),
 querySelector:q=>{assert.strictEqual(q,'.controls.card');return alpacaControls;},querySelectorAll:q=>q==='.view'?views:q==='[data-view]'?nav:q==='[data-action]'?controls:q==='[data-range]'?ranges:[]};
const context=vm.createContext({document,console,Intl,Date,Error,String,Object,Number,JSON,Option:function(label,value){const n=new Node('option');n.textContent=label;n.value=value;return n;},
 crypto:{randomUUID:()=> 'fixture-1234567890123456'},setTimeout:()=>1,clearTimeout:()=>{},
 fetch:async(path,options)=>{calls.push({path,options});return {ok:true,status:200,json:async()=>path==='/api/session'?{csrf:'synthetic-csrf'}:path==='/api/state'?state:path==='/api/workspace'?workspace:path.startsWith('/api/activity')?{events:[{seq:1,at:'2026-11-18T00:00:00Z',kind:'fixture-history',detail:{text:'test'}}],next_before:null}:{ok:true}};}});
const workspace={available:true,learning:{manifests:[{id:'eligible',version:'batch-eligible-test'}],versions:[{version:'batch-accepted-test',accepted:true,synthetic:false,reasons:[]}],rollback_available:true},protocol:{available:true,reason:'Software fixture',snapshot:{as_of:'2026-11-18T00:00:00Z',counts:{registered:12},sessions:[{session:'2026-11-10',status:'sin_observacion',registered:0,evaluated:0,missing:0,quality_passed:false}],metrics:[]}},validation:{accepted:false,diagnostic_sessions:24}};
context.confirm=()=>false;
vm.runInContext(fs.readFileSync('integrated/static/app.js','utf8'),context);
const run=code=>vm.runInContext(code,context);
async function main(){
 await new Promise(resolve=>setImmediate(resolve));
 assert.strictEqual(ids.get('app').hidden,false);
 assert.strictEqual(nav.length,8);assert.strictEqual(controls.length,7);assert(controls.some(n=>n.dataset.action==='pause_observation'));
 run('render('+JSON.stringify(state)+')');
 assert(ids.get('page-note').textContent.includes('SIMULACIÓN OFFLINE'));
 assert(ids.get('operation-badge').textContent.includes('APAGADAS'));
 for(const button of nav){button.events.click();assert.strictEqual(views.filter(v=>!v.hidden).length,1);assert.strictEqual(views.find(v=>!v.hidden).id,'view-'+button.dataset.view);assert.strictEqual(alpacaControls.hidden,button.dataset.view==='mexc','Alpaca controls hidden only inside the MEXC section');assert.strictEqual(ids.get('operation-badge').hidden,button.dataset.view==='mexc');}
 const start=controls.find(n=>n.dataset.action==='start');calls.length=0;
 start.events.click();assert.strictEqual(ids.get('start-dialog').open,true);
 assert.strictEqual(calls.filter(c=>c.path==='/api/control').length,0);
 const first=ids.get('confirm-start').events.click();const second=ids.get('confirm-start').events.click();await Promise.all([first,second]);
 const posted=calls.filter(c=>c.path==='/api/control');assert.strictEqual(posted.length,1);
 const body=JSON.parse(posted[0].options.body);assert.strictEqual(body.action,'start');assert(body.id.length>=16);
 assert.strictEqual(posted[0].options.headers['X-CSRF-Token'],'synthetic-csrf');
 assert(controls.every(n=>n.disabled===false));
 const hostile=JSON.parse(JSON.stringify(state));hostile.activity=[{at:null,kind:'<img src=x onerror=alert(1)>',detail:{text:'<script>bad</script>'}}];
 run('render('+JSON.stringify(hostile)+')');assert(ids.get('events').children[0].children[1].textContent.includes('<img'));
 assert(!fs.readFileSync('integrated/static/app.js','utf8').includes('innerHTML'));
 assert(!fs.readFileSync('integrated/static/app.js','utf8').includes('https://'));
 ids.get('open-neural').events.click();assert.strictEqual(ids.get('neural-frame').src,'/neural/');
 run('showLogin()');assert.strictEqual(ids.get('app').hidden,true);assert.strictEqual(ids.get('neural-frame').hidden,true);
 assert.strictEqual(ids.get('neural-frame').src,undefined);
 const blocked=JSON.parse(JSON.stringify(state));blocked.can_start=false;blocked.policy.authorized=false;blocked.policy.reason='Falta validación';blocked.preflight=[{name:'Protección',ok:false,detail:'SPY pendiente'}];
 run('render('+JSON.stringify(blocked)+')');assert.strictEqual(start.disabled,true);assert(start.title.includes('SPY pendiente'));assert.strictEqual(ids.get('policy-state').textContent,'NO OPERAR');
 const trial=JSON.parse(JSON.stringify(state));trial.policy={authorized:true,mode:'experimental_paper',version:'paper-manual-trial-v1',strategy_validated:false,reason:'Ensayo sin validar'};
 run('render('+JSON.stringify(trial)+')');assert(ids.get('policy-state').textContent.includes('SIN VALIDAR'));assert(ids.get('spy-title').textContent.includes('referencia'));assert.strictEqual(ids.get('spy-form').hidden,true);assert(ids.get('start-warning').textContent.includes('no validada'));
 assert.strictEqual(document.documentElement.dataset.theme,'dark');ids.get('theme-toggle').events.click();assert.strictEqual(document.documentElement.dataset.theme,'light');
 const market=JSON.parse(JSON.stringify(state));market.observation.model_observation.rows=[{symbol:'SPY',status:'reference',prediction:null},{symbol:'AAPL',status:'recent',prediction:{p_up_5m:.6,p_net:.1,stale:false}}];
 run('render('+JSON.stringify(market)+')');ids.get('market-search').value='AAP';ids.get('market-search').events.input();assert(ids.get('market-count').textContent.startsWith('1 de 2'));
 ids.get('market-search').value='';ids.get('market-filter').value='reference';ids.get('market-filter').events.change();assert.strictEqual(ids.get('market-rows').children.length,1);assert.strictEqual(ids.get('market-rows').children[0].children[0].children[0].textContent,'SPY');
 const bars=run('normalizedBars([{date:"2026-01-02",close:101},{date:"2026-01-01",close:100},{date:"bad",close:5},{date:"2026-01-02",close:102},{date:"2026-01-03",close:-1}])');assert.strictEqual(bars.length,2);assert.strictEqual(bars[1].close,102);
 calls.length=0;run('chartBars=normalizedBars([{date:"2026-01-01",close:100},{date:"2026-01-02",close:102}]);chartRange="all";drawChart()');assert.strictEqual(ids.get('price-chart').children[0].tag,'svg');assert(ids.get('chart-state').textContent.includes('2026-01-02'));assert(ids.get('chart-close').textContent.includes('102'));
 for(const b of ranges)b.events.click();assert.strictEqual(calls.length,0,'Range selection must only use loaded cache');
 run('chartBars=[];drawChart()');assert.strictEqual(ids.get('price-chart').children[0].tag,'p','Never draw an invented line without bars');
 assert.strictEqual(ids.get('chart-up').textContent,'Referencia');
 await run('enter()');
 const unified=JSON.parse(JSON.stringify(state));unified.finance={cash:'100',positions:{},last_reconciled:'2026-11-18T00:00:00Z',orders:[{symbol:'AAPL',side:'buy',status:'filled',filled_qty:'1',client_order_id:'test-order',updated_at:'2026-11-18T00:00:00Z'}],fills:[{symbol:'AAPL',side:'buy',qty:'1',price:'10',client_order_id:'test-order',transaction_time:'2026-11-18T00:00:00Z'}],events:[]};
 unified.execution={ranking:[{symbol:'AAPL',score:77,decision:'esperar',reasons:['Costo demasiado alto']}],execution:[],exits:[]};
 unified.observation.model_observation.summary={registered:12,evaluated:9,pending:2,missing:1,invalid:0};
 run('render('+JSON.stringify(unified)+');view("model")');await new Promise(resolve=>setImmediate(resolve));
 assert(ids.get('order-rows').children[0].children.some(n=>n.textContent==='test-order'));
 assert(ids.get('fill-rows').children[0].children.some(n=>n.textContent==='10'));
 assert(ids.get('decision-rows').children[0].children.some(n=>n.textContent.includes('Costo demasiado alto')));
 assert(ids.get('protocol-rows').children[0].children.some(n=>n.textContent==='sin_observacion'));
 ids.get('finance-filter').value='ZZZ';ids.get('finance-filter').events.input();assert(ids.get('order-count').textContent.startsWith('0 de 1'));
 calls.length=0;await ids.get('load-activity').events.click();assert.equal(ids.get('activity-history').children.length,1);assert(ids.get('load-activity').disabled);assert(calls.every(c=>c.options.method==='GET'));
 ids.get('training-manifest').value='eligible';ids.get('training-manifest').events.change();assert.equal(ids.get('train-analysis').disabled,false);
 calls.length=0;await ids.get('train-analysis').events.click();assert(!calls.some(c=>c.path==='/api/learning'),'No POST without explicit confirmation');
 context.confirm=()=>true;await ids.get('train-analysis').events.click();const jobs=calls.filter(c=>c.path==='/api/learning');assert.equal(jobs.length,1);assert.equal(JSON.parse(jobs[0].options.body).selection,'eligible');assert.equal(jobs[0].options.headers['X-CSRF-Token'],'synthetic-csrf');
 unified.operations.running=true;run('render('+JSON.stringify(unified)+')');assert(ids.get('train-analysis').disabled);assert(ids.get('promote-analysis').disabled);
 run('showLogin()');assert.equal(ids.get('order-rows').children.length,0);assert.equal(ids.get('protocol-rows').children.length,0);assert.equal(ids.get('activity-history').children.length,0);
 console.log('Integrated DOM PASS: 8 sections (MEXC hides Alpaca controls), 7 Alpaca controls, auth/CSRF, confirmation, brain, orders/FILL, decisions, protocol reports, guarded manual learning, filters and logout. No visual approval.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
