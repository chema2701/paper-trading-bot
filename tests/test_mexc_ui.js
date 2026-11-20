'use strict';
// DOM logic of integrated/static/mexc.js with a state produced by the real MexcService. NOT a visual approval.
// usage: node tests/test_mexc_ui.js <state.json>
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync('integrated/static/index.html','utf8');
const state=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const ids=new Map(),calls=[];
class Node{
 constructor(tag='div',id=''){this.tag=tag;this.id=id;this.textContent='';this.children=[];this.dataset={};this.hidden=false;this.events={};this.attrs={};this.classList={toggle:(n,v)=>{this[n]=v;}};this.elements={};}
 append(...n){this.children.push(...n);}
 replaceChildren(...n){this.children.length=0;this.children.push(...n);}
 addEventListener(name,fn){this.events[name]=fn;}
 setAttribute(k,v){this.attrs[k]=v;if(k==='id')ids.set(v,this);}
 get text(){return this.textContent+this.children.map(c=>typeof c==='string'?c:c.text).join(' ');}
}
for(const m of html.matchAll(/<([a-z][a-z0-9]*)\b[^>]*\bid="([^"]+)"[^>]*>/g))ids.set(m[2],new Node(m[1],m[2]));
const markets=[...html.matchAll(/data-mexc-market="([^"]+)"/g)].map(m=>{const n=new Node('button');n.dataset.mexcMarket=m[1];return n;});
const actions=[...html.matchAll(/data-mexc-action="([^"]+)"/g)].map(m=>{const n=new Node('button');n.dataset.mexcAction=m[1];return n;});
const document={createElement:t=>new Node(t),querySelectorAll:q=>q==='[data-mexc-market]'?markets:q==='[data-mexc-action]'?actions:[]};
let reply={ok:true,state};
const context=vm.createContext({Node,document,console,Date,String,Object,Number,JSON,Array,Uint8Array,Error,setTimeout:()=>1,clearTimeout:()=>{},
 crypto:{getRandomValues:a=>a},$:id=>{assert(ids.has(id),'Unknown id '+id);return ids.get(id);},
 api:async(path,method,body)=>{calls.push({path,method,body});if(path==='/api/mexc/state')return state;if(reply instanceof Error)throw reply;return reply;}});
vm.runInContext(fs.readFileSync('integrated/static/mexc.js','utf8'),context);
const P=context.PaperMexc;
const find=(node,pred)=>{if(pred(node))return node;for(const c of node.children||[]){if(typeof c==='object'){const f=find(c,pred);if(f)return f;}}return null;};
(async()=>{
 P.setView('market');await new Promise(r=>setImmediate(r));
 const deciders=ids.get('mexc-deciders').text;
 assert(deciders.includes('Spot')&&deciders.includes('Reglas experimentales mexc-rules-v1'),deciders);
 assert(deciders.includes('Candidato neuronal cripto')&&deciders.includes('experimental, no validado'),deciders);
 assert(deciders.includes('No es el modelo que decide en MEXC'),deciders);
 // spot tab: no neural option, explicit limitation
 let form=ids.get('mexc-policy-form');
 assert(form.text.includes('no se usa el modelo de futuros para spot'),form.text);
 assert(!find(form,n=>n.attrs&&String(n.attrs.value||'').startsWith('neural|')),'Spot offers no neural option');
 // futures tab
 markets.find(b=>b.dataset.mexcMarket==='futures').events.click();
 form=ids.get('mexc-policy-form');
 const neural=find(form,n=>n.attrs&&String(n.attrs.value||'').startsWith('neural|'));
 assert(neural,'Futures offers the evaluated candidate');
 assert.strictEqual(ids.get('mexc-decider-badge').textContent,'NEURONAL EXPERIMENTAL');
 const dec=ids.get('mexc-decisions').text;
 assert(dec.includes('Neuronal')&&dec.includes('largo 70.0 %'),dec);
 assert(dec.includes('Horizonte del pronóstico cumplido')||dec.includes('entrada')||dec.includes('esperar'),dec);
 const fc=ids.get('mexc-forecasts').text;
 assert(fc.includes('BTC_USDT')&&fc.includes('70.0 %'),fc);
 assert(ids.get('mexc-forecast-summary').textContent.includes('registrados antes de conocer su resultado'));
 assert(ids.get('mexc-candidate-limits').text.length>0);
 assert(ids.get('mexc-policy').textContent.includes('nunca se sustituye por reglas'));
 // confirmation required in the UI before posting a neural selection
 calls.length=0;
 const fd=new Map([['policy',neural.attrs.value]]);
 context.FormData=function(){return {get:k=>fd.get(k)};};
 await form.events.submit({preventDefault(){},target:form});
 assert(!calls.some(c=>c.path==='/api/mexc/policy'),'No POST without confirmation');
 assert(ids.get('mexc-policy-result').textContent.includes('confirmación'));
 fd.set('confirm','on');
 await form.events.submit({preventDefault(){},target:form});
 const post=calls.find(c=>c.path==='/api/mexc/policy');
 assert(post&&post.method==='POST'&&post.body.policy==='neural'&&post.body.confirm_experimental===true&&post.body.market==='futures',JSON.stringify(post));
 assert(ids.get('mexc-policy-result').textContent.includes('No se inició ninguna sesión'));
 // brain note when the brain view is opened
 P.setView('neural');await new Promise(r=>setImmediate(r));
 const brain=ids.get('brain-mexc-deciders').textContent;
 assert(brain.includes('spot → Reglas')&&brain.includes('futuros → Neuronal')&&brain.includes('no corresponde'),brain);
 P.clear();
 assert.strictEqual(ids.get('mexc-forecasts').children.length,0);
 console.log('mexc UI DOM: OK');
})().catch(e=>{console.error(e);process.exit(1);});
