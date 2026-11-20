'use strict';
// DOM logic of Cartera OKX DEMO and the Mercado universe card against JSON produced by the REAL service over a FAKE OKX.
// usage: node tests/test_okx_portfolio_ui.js <dir with state.json portfolio.json live.json chart.json empty.json>. NOT a visual approval.
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const dir=process.argv[2],J=n=>JSON.parse(fs.readFileSync(path.join(dir,n),'utf8'));
const html=fs.readFileSync('integrated/static/index.html','utf8');
const state=J('state.json'),portfolio=J('portfolio.json'),live=J('live.json'),chart=J('chart.json'),empty=J('empty.json');
const ids=new Map(),calls=[],timeouts=[];
class Node{
 constructor(tag='div',id=''){this.tag=tag;this.id=id;this.textContent='';this.children=[];this.dataset={};this.hidden=false;this.events={};this.attrs={};this.value='';this.disabled=false;
  this.cls={};this.classList={toggle:(n,v)=>{this.cls[n]=v===undefined?!this.cls[n]:!!v;}};this.open=false;this.elements={};}
 append(...n){this.children.push(...n);}
 replaceChildren(...n){this.children.length=0;this.children.push(...n);}
 addEventListener(name,fn){this.events[name]=fn;}
 setAttribute(k,v){this.attrs[k]=v;}
 showModal(){this.open=true;}close(){this.open=false;}reset(){}click(){if(this.events.click)this.events.click({});}
 get text(){return this.textContent+' '+this.children.map(c=>typeof c==='string'?c:c.text).join(' ');}
}
for(const m of html.matchAll(/<([a-z][a-z0-9]*)\b[^>]*\bid="([^"]+)"[^>]*>/g))ids.set(m[2],new Node(m[1],m[2]));
const uf=ids.get('okx-universe-form');for(const k of ['spot','swap','refresh_minutes'])uf.elements[k]=new Node('input');
const collect=(attr,key,tag='button')=>[...html.matchAll(new RegExp(attr+'="([^"]+)"','g'))].map(m=>{const n=new Node(tag);n.dataset[key]=m[1];return n;});
const envButtons=collect('data-env','env').filter(b=>b.dataset.env!=='mexc'||true);
const sortButtons=collect('data-sort','sort'),cols=collect('data-col','col','th'),goto=collect('data-goto','goto');
const navs={};for(const v of ['market','portfolio']){navs[v]=new Node('button');navs[v].dataset.view=v;navs[v].events.click=()=>{navs.clicked=v;};}
const docEvents={};
const document={hidden:false,createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t),addEventListener:(n,f)=>{docEvents[n]=f;},
 querySelector:q=>{const m=q.match(/data-view="([a-z]+)"/);return m?navs[m[1]]:null;},
 querySelectorAll:q=>({'button[data-env]':envButtons,'[data-env]':envButtons,'[data-goto]':goto,'.okx-sort':sortButtons,'.okx-pf-table th[data-col]':cols,'#okx-steps li':[]})[q]||[]};
let livePayload=live,pfPayload=portfolio,failLive=false;
const mem={};
const context=vm.createContext({Node,document,console,Date,String,Object,Number,JSON,Array,Error,Math,Map,Set,Promise,isNaN,Infinity,encodeURIComponent,
 localStorage:{getItem:k=>k in mem?mem[k]:null,setItem:(k,v)=>{mem[k]=String(v);}},
 setTimeout:(fn,ms)=>{timeouts.push(ms);return timeouts.length;},clearTimeout:()=>{},
 $:id=>{assert(ids.has(id),'Unknown id '+id);return ids.get(id);},
 api:async(p,method,body)=>{calls.push({path:p,method:method||'GET',body});
  if(p.startsWith('/api/okx/state'))return state;
  if(p.startsWith('/api/okx/portfolio'))return pfPayload;
  if(p.startsWith('/api/okx/live')){if(failLive)throw new Error('Failed to fetch');return livePayload;}
  if(p.startsWith('/api/okx/chart'))return Object.assign({},chart,{inst_id:decodeURIComponent(p.split('instId=')[1].split('&')[0])});
  if(p.startsWith('/api/okx/universe'))return {ok:true,state};
  throw new Error('unexpected '+p);}});
vm.runInContext(fs.readFileSync('integrated/static/okx.js','utf8'),context);
const O=context.PaperOkx,tick=async()=>{for(let i=0;i<8;i++)await new Promise(r=>setImmediate(r));};
const find=(node,pred)=>{let hit=null;(function walk(x){if(hit||!x||typeof x!=='object')return;if(pred(x)){hit=x;return;}for(const c of x.children||[])walk(c);})(node);return hit;};
const rowsOf=()=>ids.get('okx-pf-body').children,insts=()=>rowsOf().map(r=>r.attrs['data-inst']);
(async()=>{
 // ---- Cartera: read-only loading, 1 s live + 10 s portfolio, nothing sent
 O.setView('portfolio');await tick();
 assert(calls.some(c=>c.path==='/api/okx/portfolio')&&calls.some(c=>c.path==='/api/okx/live'),'portfolio and live requested');
 assert(calls.every(c=>c.method==='GET'),'Cartera only performs GET: '+JSON.stringify(calls));
 assert(timeouts.includes(1000)&&timeouts.includes(10000),'live every second, full portfolio every 10 s: '+timeouts);
 assert(!calls.some(c=>c.path.startsWith('/api/okx/state')),'Cartera does not need the heavy state');
 const P=portfolio,rows=rowsOf();
 assert.strictEqual(rows.length,P.positions.length);assert.strictEqual(rows.length,3);
 assert.strictEqual(ids.get('okx-pf-count').textContent,'3 / 10');
 const tiles=ids.get('okx-pf-tiles').text;
 for(const label of ['Patrimonio de la cuenta','incluye fondos iniciales','Efectivo USDT','Exposición del bot','Margen del bot','No realizado (bot)','Realizado (bot)','Comisiones pagadas'])assert(tiles.includes(label),label);
 assert(ids.get('okx-pf-attribution').textContent.includes('fondos iniciales'),'attribution note');
 // every row: symbol+name, type+side, real sparkline, qty, entry, valuation basis, nominal, P/L with base, margin, protection
 const c20=rows.find(r=>r.attrs['data-inst']==='C20-USDT-SWAP'),c30=rows.find(r=>r.attrs['data-inst']==='C30-USDT-SWAP'),btc=rows.find(r=>r.attrs['data-inst']==='BTC-USDT');
 assert(btc.children[0].text.includes('Bitcoin')&&btc.children[1].text.includes('Spot')&&btc.children[9].text.includes('Contado'),'spot row');
 assert(c30.children[1].text.includes('Corto')&&c30.children[1].text.includes('Perpetuo'),'short perpetual');
 assert(c20.children[0].text.includes('parcial'),'partial fill flagged');
 assert(c30.children[2].children[0].tag==='svg','real sparkline drawn');
 assert(c30.children[5].text.includes('venta (ask)')&&btc.children[5].text.includes('compra (bid)'),'valuation basis shown');
 assert.strictEqual(c30.children[8].attrs.title,'Sobre el nominal de entrada');
 assert(c30.children[9].text.includes('1x'),'margin and leverage');
 assert(c30.children[10].text.includes('Nativa en OKX')||c30.children[10].text.includes('Local'),'protection state');
 assert(String(c20.children[5].attrs.class).includes('stale'),'old quote marked: '+c20.children[5].attrs.class);
 assert(ids.get('okx-pf-live').textContent.includes('antigua'),'badge reports old quotes: '+ids.get('okx-pf-live').textContent);
 // other assets: OKX initial funds are not the bot's
 const assets=ids.get('okx-pf-assets').text;assert(assets.includes('BTC')&&assets.includes('OKB')&&assets.includes('no del bot'),assets);
 assert(ids.get('okx-okx-positions').text.includes('C88-USDT-SWAP'),'manual perpetual shown apart');
 assert(ids.get('okx-orders').children.length>=3&&ids.get('okx-fills').children.length>=3,'orders and fills');
 assert(ids.get('okx-pf-costs').text.includes('Comisiones pagadas')&&ids.get('okx-pf-costs').text.includes('Financiación'),'history and costs');
 // ---- sorting, filtering and selection never send anything
 const upl=sortButtons.find(b=>b.dataset.sort==='upl');upl.events.click();
 const desc=P.positions.slice().sort((a,b)=>Number(b.unrealized)-Number(a.unrealized)).map(p=>p.inst_id);
 assert.deepStrictEqual(insts(),desc,'sorted by P/L descending');
 upl.events.click();assert.deepStrictEqual(insts(),desc.slice().reverse(),'second click: ascending');
 assert.strictEqual(cols.find(c=>c.dataset.col==='upl').attrs['aria-sort'],'ascending');
 ids.get('okx-pf-kind').value='spot';ids.get('okx-pf-kind').events.change();assert.deepStrictEqual(insts(),['BTC-USDT']);
 ids.get('okx-pf-kind').value='';ids.get('okx-pf-side').value='short';ids.get('okx-pf-side').events.change();assert.deepStrictEqual(insts(),['C30-USDT-SWAP']);
 ids.get('okx-pf-side').value='';ids.get('okx-pf-search').value='c20';ids.get('okx-pf-search').events.input();assert.deepStrictEqual(insts(),['C20-USDT-SWAP']);
 ids.get('okx-pf-search').value='zzz';ids.get('okx-pf-search').events.input();assert(!ids.get('okx-pf-empty').hidden&&ids.get('okx-pf-empty').textContent.includes('filtro'));
 ids.get('okx-pf-search').value='';ids.get('okx-pf-search').events.input();
 const row=rowsOf().find(r=>r.attrs['data-inst']==='C30-USDT-SWAP');row.events.click();await tick();
 assert(calls.some(c=>c.path.startsWith('/api/okx/chart?instId=C30-USDT-SWAP')),'row click loads its big chart');
 assert(ids.get('okx-chart').children.length>20,'candles drawn');assert(ids.get('okx-chart-note').textContent.includes('ejecuciones reales'));
 assert(ids.get('okx-pf-chart-title').textContent.includes('Corto'),ids.get('okx-pf-chart-title').textContent);
 const svgText=ids.get('okx-chart').text;assert(svgText.includes('Stop')&&svgText.includes('Objetivo')&&svgText.includes('Entrada'),'levels on the chart');
 assert(calls.every(c=>c.method==='GET'),'sorting/filtering/selecting performed no POST');
 // ---- live merge: a new quote updates the row; same data does not re-render
 const before=JSON.stringify(rowsOf().map(r=>r.text));
 livePayload=JSON.parse(JSON.stringify(live));const lp=livePayload.positions.find(p=>p.inst_id==='C30-USDT-SWAP');lp.unrealized='0.5000';lp.pct='5.00';
 O.setView('portfolio');await tick();
 assert(rowsOf().find(r=>r.attrs['data-inst']==='C30-USDT-SWAP').children[7].textContent.includes((0.5).toLocaleString('es-MX',{minimumFractionDigits:4})),'live value applied');
 assert.notStrictEqual(JSON.stringify(rowsOf().map(r=>r.text)),before);
 // ---- server unreachable: shown, values kept
 failLive=true;O.setView('portfolio');await tick();
 assert(ids.get('okx-pf-live').textContent.includes('Sin conexión con el servidor local'),ids.get('okx-pf-live').textContent);
 assert.strictEqual(rowsOf().length,3,'last values kept while offline');failLive=false;
 // ---- hidden tab: visual work stops (the bot keeps running on the server)
 document.hidden=true;const n0=timeouts.length,c0=calls.length;docEvents.visibilitychange();await tick();
 assert.strictEqual(timeouts.length,n0,'no timers scheduled while hidden');assert.strictEqual(calls.length,c0,'no requests while hidden');
 assert(Object.values(O._debug().timers).every(v=>v===0),'timers cleared');
 document.hidden=false;docEvents.visibilitychange();await tick();assert(timeouts.length>n0,'resumes when visible');
 // ---- empty portfolio
 pfPayload=empty;livePayload=Object.assign({},live,{positions:[],stale:[]});O.setView('portfolio');await tick();
 assert.strictEqual(rowsOf().length,0);assert(ids.get('okx-pf-empty').textContent.includes('Sin posiciones abiertas del bot'));
 // ---- Mercado: universe card (no portfolio duplicate), settings form
 calls.length=0;O.setView('market');envButtons.find(b=>b.dataset.env==='okx').events.click();await tick();
 assert(calls.some(c=>c.path==='/api/okx/state')&&calls.every(c=>c.method==='GET'));
 const cap=ids.get('okx-cap').text;assert(cap.includes('Spot')&&cap.includes('Perpetuos')&&cap.includes('Cobertura neuronal')&&cap.includes('Posiciones abiertas'),cap);
 assert(cap.includes(`${state.capabilities.spot.observed} / ${state.capabilities.spot.requested}`),'requested vs observed');
 assert.strictEqual(ids.get('okx-observed').children.length,state.capabilities.spot.observed+state.capabilities.swap.observed+state.capabilities.spot.pinned+state.capabilities.swap.pinned);
 assert(ids.get('okx-discarded').children.length>0&&ids.get('okx-discarded').text.includes('spread'),'discard reasons');
 assert(ids.get('okx-mini').text.includes('Posiciones del bot'),'compact summary in Mercado');
 assert.strictEqual(String(uf.elements.spot.value),'20');assert.strictEqual(String(uf.elements.spot.max),'60');
 uf.elements.spot.value='60';uf.elements.swap.value='60';uf.elements.refresh_minutes.value='30';
 await uf.events.submit({preventDefault(){},target:uf});await tick();
 const posts=calls.filter(c=>c.method==='POST');assert.strictEqual(posts.length,1);assert.strictEqual(posts[0].path,'/api/okx/universe');
 assert.strictEqual(JSON.stringify(posts[0].body),JSON.stringify({universe:{spot:60,swap:60,refresh_minutes:30}}));
 goto.find(b=>b.dataset.goto==='portfolio').events.click();assert.strictEqual(navs.clicked,'portfolio','link from Mercado to Cartera');
 // ---- requirement sections, key authorization and universe gaps (20/11)
 assert(!ids.get('okx-limits').text.includes('no restringe instrumentos'),'the false claim about per-key instruments is gone');
 assert(ids.get('okx-limits').text.includes('50123'),'limits explain the 50123 key restriction');
 const secText=ids.get('okx-check-sections').text;
 assert(state.check&&state.check.sections?secText.includes('Spot')&&secText.includes('Perpetuos')&&secText.includes('Autorización'):secText.includes('versión anterior'),secText);
 assert(ids.get('okx-gap').text.includes('solicitados')&&ids.get('okx-gap').text.includes('operables ahora'),ids.get('okx-gap').text);
 assert(ids.get('okx-auth-tiles').text.includes('Sin verificar')&&ids.get('okx-auth-source').textContent.includes('consulta oficial'),'authorization card');
 assert(ids.get('okx-observed').children[0].text.match(/Autorizado|Bloqueado|Sin verificar|volver/),'authorization column');
 pfPayload=portfolio;O.setView('portfolio');await tick();
 assert(ids.get('okx-order-classes').text.includes('ejecutada')&&ids.get('okx-order-classes').text.includes('Rechazadas por permisos'),'order classes in Cartera: '+ids.get('okx-order-classes').text);
 assert(ids.get('okx-orders').children.some(r=>r.text.match(/Ejecutada|Cancelada/)),'order rows labelled by class');
 // ---- Modelo / Cerebro / Históricos / Actividad show OKX when OKX DEMO is selected; only GET
 calls.length=0;
 for(const v of ['model','neural','history','activity']){O.setView(v);await tick();}
 assert(calls.length>0&&calls.every(c=>c.method==='GET'&&c.path==='/api/okx/state'),JSON.stringify(calls));
 assert(ids.get('okx-model-policy').textContent.includes('okx-rules-v1'),ids.get('okx-model-policy').textContent);
 assert(ids.get('okx-model-summary').text.includes('no cuentan como entrenamiento'),'attempts vs trainings');
 assert(ids.get('okx-model-req').children.length===2,'requirements per market');
 assert(!ids.get('okx-model-stage').textContent.includes('MEXC'),ids.get('okx-model-stage').textContent);
 assert(ids.get('okx-brain-info').text.includes('No existe modelo neuronal OKX')&&ids.get('okx-brain-info').text.includes('no controla OKX'),'brain names the platform');
 assert(ids.get('okx-activity').children.length>0&&ids.get('okx-activity').text.includes('OKX DEMO'),'activity labelled OKX DEMO');
 assert.strictEqual(ids.get('view-model').dataset.env,'okx');
 console.log('OK okx portfolio DOM');
})().catch(e=>{console.error(e);process.exit(1);});
