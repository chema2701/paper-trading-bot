'use strict';
// File selection, explicit upload, local read failures and rejected/repeated requests. No credentials or network.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync('integrated/static/index.html','utf8');
const script=fs.readFileSync('integrated/static/alerts.js','utf8');
const tick=async()=>{for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));};
function setup(){
 const ids=new Map();for(const m of html.matchAll(/\bid="([^"]+)"/g))ids.set(m[1],{id:m[1],textContent:'',value:'selected.json',dataset:{},events:{},addEventListener(k,f){this.events[k]=f;}});
 ids.get('view-status').hidden=false;
 const state={settings:{enabled:true,markets:{}},firebase:{client:false,server_credential:false},devices:[],recent:[],evaluation:{}};
 const calls=[],env={ids,calls,reply:null,readError:false};
 const context=vm.createContext({console,csrf:'session',setTimeout:()=>1,clearTimeout:()=>{},confirm:()=>false,
  document:{readyState:'complete',getElementById:id=>{assert(ids.has(id),id);return ids.get(id);},querySelectorAll:()=>[]},
  FileReader:class{readAsText(file){if(env.readError){this.onerror();return;}this.result=file.text;this.onload();}},
  api:async(path,method,body)=>{calls.push({path,method,body});if(!method)return state;if(env.reply instanceof Error)throw env.reply;
   if(typeof env.reply==='function')return env.reply();return {state:env.reply||state};}});
 vm.runInContext(script,context);return env;
}
function choose(env,text='{}',size=text.length){const input=env.ids.get('al-gs');input.files=[{text,size}];input.events.change({target:input});return input;}
function message(env){return env.ids.get('al-gs-note').textContent;}
(async()=>{
 let env=setup();await tick();choose(env);assert(message(env).includes('Pulsa «Cargar»'));
 assert(!env.calls.some(c=>c.method==='POST'),'Selecting a file does not send it');
 await env.ids.get('al-gs-upload').onclick();await tick();
 assert(env.calls.some(c=>c.body?.action==='firebase_client'));assert(message(env).includes('cargada'));
 assert.strictEqual(env.ids.get('al-gs').value,'');assert.strictEqual(env.ids.get('al-gs-upload').disabled,false);

 env=setup();await tick();choose(env);env.reply=new Error('google-services.json no válido o sin una app Android con paquete mx.paper.alertas');
 env.ids.get('al-gs-upload').onclick();await tick();assert(message(env).includes('mx.paper.alertas'));
 assert.strictEqual(env.ids.get('al-gs').value,'selected.json','A rejected file remains available for retry');
 env.reply=null;env.ids.get('al-gs-upload').onclick();await tick();assert(message(env).includes('cargada'));

 for(const[text,size,part]of [['bad JSON',8,'JSON válido'],['',0,'vacío'],['{}',16001,'demasiado grande']]){
  env=setup();await tick();choose(env,text,size);env.ids.get('al-gs-upload').onclick();await tick();
  assert(message(env).includes(part),message(env));assert(!env.calls.some(c=>c.method==='POST'));
 }
 env=setup();await tick();choose(env);env.readError=true;env.ids.get('al-gs-upload').onclick();await tick();
 assert(message(env).includes('No se pudo leer'));assert.strictEqual(env.ids.get('al-gs-upload').disabled,false);
 env.readError=false;env.ids.get('al-gs-upload').onclick();await tick();assert(message(env).includes('cargada'));

 env=setup();await tick();let release;env.reply=()=>new Promise(r=>{release=r;});
 env.ids.get('al-enabled').events.change();await tick();choose(env);env.ids.get('al-gs-upload').onclick();await tick();
 assert(message(env).includes('otra acción'));assert(!env.calls.some(c=>c.body?.action==='firebase_client'));
 release({state:{settings:{markets:{}},firebase:{},devices:[],recent:[]}});await tick();env.reply=null;
 env.ids.get('al-gs-upload').onclick();await tick();assert(message(env).includes('cargada'));
 console.log('PASS: selection, upload, rejection/retry, invalid/empty/oversize JSON, read failure/retry, concurrent action/retry. No network.');
})().catch(error=>{console.error(error);process.exitCode=1;});
