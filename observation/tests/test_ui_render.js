'use strict';
// Software-only DOM fixture. No browser, network, screenshots or user UI interaction.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const ids=new Map(),created=[];
class Node{
  constructor(tag,id){this.tag=tag;this.id=id||'';this.children=[];this.textContent='';this.hidden=false;this.value='';this.dataset={};this.attrs={};this.events={};this.className='';this.classList={add:()=>{},remove:()=>{},toggle:()=>{}};created.push(this);}
  append(...nodes){for(const node of nodes){if(node?.tag==='#fragment')this.children.push(...node.children);else this.children.push(node);}}
  replaceChildren(...nodes){this.children=[];this.textContent='';this.append(...nodes);}
  replaceWith(other){if(this.id)ids.set(this.id,other);}
  setAttribute(k,v){this.attrs[k]=v;if(k==='hidden')this.hidden=true;}
  removeAttribute(k){delete this.attrs[k];if(k==='hidden')this.hidden=false;}
  toggleAttribute(k,force){if(force){this.setAttribute(k,'');}else this.removeAttribute(k);}
  addEventListener(kind,fn){this.events[kind]=fn;}
  click(){if(this.events.click)this.events.click({target:this,preventDefault(){}});}
  scrollIntoView(){}
  querySelector(){return new Node('button');}
}
function get(id){if(!ids.has(id))ids.set(id,new Node('div',id));return ids.get(id);}
const nav=['markets','model','portfolio','activity'].map(view=>{const n=new Node('button');n.dataset.view=view;return n;});
const views=nav.map(n=>get('view-'+n.dataset.view));
const document={hidden:false,getElementById:get,createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t),createDocumentFragment:()=>new Node('#fragment'),addEventListener(){},querySelector:()=>nav[0],querySelectorAll:q=>q==='[data-view]'?nav:q==='.view'?views:q==='[data-period]'?[]:q==='[data-prediction-symbol]'?created.filter(n=>n.dataset.predictionSymbol):[]};
let network=0;
const context=vm.createContext({document,console,Intl,Date,Number,Math,performance:{now:()=>0},matchMedia:()=>({matches:false}),setInterval:()=>0,fetch:()=>{network++;throw Error('network forbidden in DOM fixture');}});
let code=fs.readFileSync('dashboard/static/app.js','utf8');
const boot="(async()=>{try{const result=await api('/api/session');csrf=result.csrf;await poll();}catch{showLogin();}})();";
assert(code.includes(boot));code=code.replace(boot,'');vm.runInContext(code,context);
const p={symbol:'AAPL',p_up_5m:.61,p_net:.12,issued_at:'2026-11-09T15:31:03Z',input_available_at:'2026-11-09T15:31:02Z',signal_time:'2026-11-09T15:31:00Z',valid_until:'2026-11-09T15:32:00Z',stale:false,outcome:{status:'pending'}};
const fixture={server_time:'2026-11-09T15:31:04Z',error:null,refresh:{enabled:true},model_observation:{mode:'software_test_fixture',model_family:'mlp',model_version:'minute-probability-v1',model_sha256:'a'.repeat(64),metadata:{market:{is_open:true},last_request_status:200,last_received_at:p.input_available_at,last_latency_ms:2,clock_offset_seconds:0,last_error:null},summary:{loaded:true,registered:2,pending:1,evaluated:1,missing:0,scores:{up_5m:{samples:1,brier:.2},net_positive:{samples:1,brier:.1}}},costs:{spread_bps:8,slippage_bps_per_side:2,fee_bps_per_side:.5},cadence:'software fixture',rows:[{symbol:'SPY',status:'reference',prediction:null},{symbol:'AAPL',status:'ready',prediction:p}],recent_outcomes:[]}};
context.fixture=fixture;vm.runInContext("state=fixture;connected=true;selected='AAPL';serverTime=Date.parse(fixture.server_time);serverReceived=0;renderModel();",context);
let tests=0;function check(name,fn){fn();tests++;console.log('ok '+name);}
check('probabilities separated and fixture identified',()=>{assert.equal(get('selected-p-up').textContent,'61.00%');assert.equal(get('selected-p-net').textContent,'12.00%');assert(get('model-identity').textContent.includes('PRUEBA DE SOFTWARE'));});
check('SPY absence is not zero probability',()=>{vm.runInContext("selected='SPY';renderModelDetail();",context);assert.equal(get('selected-p-up').textContent,'—');assert(get('selected-model-status').textContent.includes('referencia'));});
check('expiry is updated locally without network',()=>{vm.runInContext("selected='AAPL';serverTime=Date.parse('2026-11-09T15:32:01Z');renderModelFreshness();",context);assert(get('selected-model-status').textContent.includes('caducada'));assert.equal(network,0);});
check('pause marks cached probability stale',()=>{fixture.refresh.enabled=false;vm.runInContext("serverTime=Date.parse(fixture.server_time);renderModel();",context);assert(get('selected-model-status').textContent.includes('pausada'));});
check('empty score sample remains unknown',()=>{fixture.model_observation.summary={loaded:false,scores:{}};vm.runInContext('renderModel();',context);assert.equal(get('model-registered').textContent,'—');assert(get('model-score-summary').textContent.includes('todavía'));});
check('chart SVG hidden attribute toggles correctly',()=>{vm.runInContext("history={bars:[{date:'2026-11-06',close:100},{date:'2026-11-09',close:101}],origin:'simulation',source:'SOFTWARE'};period='all';drawChart();",context);assert.equal(get('chart').hidden,false);vm.runInContext('history.bars=[];drawChart();',context);assert.equal(get('chart').hidden,true);});
check('legacy mode hides model card',()=>{fixture.model_observation=null;vm.runInContext('renderModel();',context);assert.equal(get('model-nav').hidden,true);assert.equal(get('model-detail').hidden,true);});
check('protocol future counts stay unknown and registration stays inactive',()=>{
  fixture.prospective_protocol={closed_sessions:0,total_sessions:10,published_sessions:0,qualified_sessions:0,activated:false,last_report_cut:null,last_error:null,generating:false,conclusion:'evidencia insuficiente',sessions:[{session:'2026-11-10',status:'programada',registered:null,evaluated:null,pending:null,missing:null,invalid:null,late_resolutions:null,coverage:null}]};
  vm.runInContext('renderProtocol();',context);
  assert.equal(get('protocol-card').hidden,false);assert(get('protocol-progress').textContent.includes('sin activar'));
  assert.equal(get('protocol-sessions').children[0].children[2].textContent,'—');assert.equal(get('protocol-sessions').children[0].children[8].textContent,'—');
});
check('closed unobserved session is explicit without zero probabilities',()=>{
  const q=fixture.prospective_protocol;q.activated=true;q.closed_sessions=1;q.published_sessions=1;
  q.sessions[0]={session:'2026-11-10',status:'sin_observacion',registered:0,evaluated:0,pending:0,missing:0,invalid:0,late_resolutions:0,coverage:null};
  vm.runInContext('renderProtocol();',context);
  assert.equal(get('protocol-sessions').children[0].children[1].textContent,'Sin observación');
  assert.equal(get('protocol-sessions').children[0].children[8].textContent,'—');assert.equal(network,0);
});
check('legacy profile hides protocol progress',()=>{delete fixture.prospective_protocol;vm.runInContext('renderProtocol();',context);assert.equal(get('protocol-card').hidden,true);});
console.log(JSON.stringify({software_only:true,dom_fixture_tests:tests,passed:tests,network_calls:network,visual_approval:false}));