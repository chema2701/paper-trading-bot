'use strict';
// DOM logic only. This is NOT a browser/visual/mobile approval.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync('integrated/static/index.html','utf8');
const ids=new Map(),views=[],nav=[],controls=[],calls=[];
class Node{
 constructor(tag='div',id=''){this.tag=tag;this.id=id;this.textContent='';this.children=[];this.dataset={};this.hidden=false;this.value='';this.disabled=false;this.events={};this.options=this.children;this.classList={toggle:(name,value)=>{this[name]=value;}};}
 append(...nodes){this.children.push(...nodes);}
 replaceChildren(...nodes){this.children.length=0;this.children.push(...nodes);}
 addEventListener(name,fn){this.events[name]=fn;}
 removeAttribute(name){delete this[name];}
 showModal(){this.open=true;}
 close(){this.open=false;}
}
for(const match of html.matchAll(/<([a-z][a-z0-9]*)\b[^>]*\bid="([^"]+)"[^>]*>/g)){const n=new Node(match[1],match[2]);ids.set(n.id,n);if(n.id.startsWith('view-'))views.push(n);}
for(const match of html.matchAll(/data-view="([^"]+)"/g)){const n=new Node('button');n.dataset.view=match[1];nav.push(n);}
for(const match of html.matchAll(/data-action="([^"]+)"/g)){const n=new Node('button');n.dataset.action=match[1];controls.push(n);}
const state={profile:{version:'paper-cash-10-v1',max_positions:10,per_entry_usd:'10'},policy:{authorized:true,version:'test',reason:'synthetic'},can_start:true,operations:{entries_enabled:false,running:false,last_error:null},
 environment:'software_test_fixture',preflight:[],finance:null,execution:null,observation:{model_observation:{enabled:false,metadata:{},rows:[{symbol:'AAPL',status:'awaiting_closed_bars',prediction:null}]}},
 archive:null,neural_explorer:null,activity:[],learning:{state:'recopilando',active_model:'frozen'},last_cycle:null};
const document={getElementById:id=>{assert(ids.has(id),'Unknown HTML id '+id);return ids.get(id);},createElement:tag=>new Node(tag),
 querySelectorAll:q=>q==='.view'?views:q==='[data-view]'?nav:q==='[data-action]'?controls:[]};
const context=vm.createContext({document,console,Intl,Date,Error,String,Object,Number,JSON,Option:function(label,value){const n=new Node('option');n.textContent=label;n.value=value;return n;},
 crypto:{randomUUID:()=> 'fixture-1234567890123456'},setTimeout:()=>1,clearTimeout:()=>{},
 fetch:async(path,options)=>{calls.push({path,options});return {ok:true,status:200,json:async()=>path==='/api/session'?{csrf:'synthetic-csrf'}:path==='/api/state'?state:{ok:true}};}});
vm.runInContext(fs.readFileSync('integrated/static/app.js','utf8'),context);
const run=code=>vm.runInContext(code,context);
async function main(){
 await new Promise(resolve=>setImmediate(resolve));
 assert.strictEqual(ids.get('app').hidden,false);
 assert.strictEqual(nav.length,7);assert.strictEqual(controls.length,7);assert(controls.some(n=>n.dataset.action==='pause_observation'));
 run('render('+JSON.stringify(state)+')');
 assert(ids.get('page-note').textContent.includes('SIMULACIÓN OFFLINE'));
 assert(ids.get('operation-badge').textContent.includes('APAGADAS'));
 for(const button of nav){button.events.click();assert.strictEqual(views.filter(v=>!v.hidden).length,1);assert.strictEqual(views.find(v=>!v.hidden).id,'view-'+button.dataset.view);}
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
 console.log('Integrated DOM: login, 7 sections, 7 controls, profile confirmation, blocked start reasons, double click, CSRF, synthetic label, safe text and logout PASS. No visual approval.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
