'use strict';
// DOM logic of the MEXC operations terminal against a state/chart/equity/inspect produced by the real service. NOT a visual approval.
// usage: node tests/test_terminal_ui.js <dir with state.json chart.json chart-open.json equity.json inspect.json>
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const dir=process.argv[2],J=n=>JSON.parse(fs.readFileSync(path.join(dir,n),'utf8'));
const html=fs.readFileSync('integrated/static/index.html','utf8');
const state=J('state.json'),chart=J('chart.json'),chartOpen=J('chart-open.json'),equity=J('equity.json'),inspect=J('inspect.json');
const ids=new Map(),calls=[];
class Node{
 constructor(tag='div',id=''){this.tag=tag;this.id=id;this.textContent='';this.children=[];this.dataset={};this.hidden=false;this.events={};this.attrs={};this.value='';this.classList={toggle:(n,v)=>{this[n]=v;}};this.open=false;this.elements={};}
 append(...n){this.children.push(...n);}
 replaceChildren(...n){this.children.length=0;this.children.push(...n);}
 addEventListener(name,fn){this.events[name]=fn;}
 setAttribute(k,v){this.attrs[k]=v;if(k==='id')ids.set(v,this);}
 showModal(){this.open=true;}
 close(){this.open=false;this.elements={};}
 get text(){return this.textContent+this.children.map(c=>typeof c==='string'?c:c.text).join(' ');}
}
for(const m of html.matchAll(/<([a-z][a-z0-9]*)\b[^>]*\bid="([^"]+)"[^>]*>/g))ids.set(m[2],new Node(m[1],m[2]));
const collect=(attr,key)=>[...html.matchAll(new RegExp(attr+'="([^"]+)"','g'))].map(m=>{const n=new Node('button');n.dataset[key]=m[1];return n;});
const lists={'[data-mexc-market]':collect('data-mexc-market','mexcMarket'),'[data-mexc-action]':collect('data-mexc-action','mexcAction'),'[data-mx-range]':collect('data-mx-range','mxRange'),'[data-mx-target]':collect('data-mx-target','mxTarget')};
const document={createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t),querySelectorAll:q=>lists[q]||[]};
let liveState=JSON.parse(JSON.stringify(state));
const context=vm.createContext({Node,document,console,Date,String,Object,Number,JSON,Array,Uint8Array,Error,Math,Map,Set,Promise,setTimeout:()=>1,clearTimeout:()=>{},encodeURIComponent,
 crypto:{getRandomValues:a=>a},FormData:function(){return {get:()=>null};},
 $:id=>{assert(ids.has(id),'Unknown id '+id);return ids.get(id);},
 api:async(p,method,body)=>{calls.push({path:p,method:method||'GET',body});
  if(p.startsWith('/api/mexc/state'))return liveState;
  if(p.startsWith('/api/mexc/chart'))return p.includes('AAA_USDT')?chartOpen:chart;
  if(p.startsWith('/api/mexc/equity'))return equity;
  if(p.startsWith('/api/mexc/inspect'))return inspect;
  if(p.startsWith('/api/mexc/control'))return {ok:true,state:Object.assign({},liveState,{action_report:{spot:'sesión detenida',futures:'sesión detenida'}})};
  if(p.startsWith('/api/mexc/prepare-shutdown'))return {receipt:{at:'2026-11-19T20:00:00Z',backup:'runtime/mexc/shutdown-backups/x',open_positions:{spot:[{}],futures:[{}]},warning:'AVISO',how:'Ctrl+C'}};
  return {ok:true};}});
vm.runInContext(fs.readFileSync('integrated/static/mexc.js','utf8'),context);
vm.runInContext(fs.readFileSync('integrated/static/terminal.js','utf8'),context);
const P=context.PaperMexc;
const tick=async()=>{for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));};
const fmt=v=>Number(v).toLocaleString('es-MX',{minimumFractionDigits:2,maximumFractionDigits:2});
const count=(node,tag)=>{let n=0;(function walk(x){if(x.tag===tag)n++;for(const c of x.children||[])if(typeof c==='object')walk(c);})(node);return n;};
(async()=>{
 P.setView('market');await tick();
 // --- read-only rendering must not start or change anything
 assert(calls.length>=3&&calls.every(c=>c.method==='GET'),'Showing the terminal only performs GET: '+JSON.stringify(calls.map(c=>c.method+' '+c.path)));
 // --- summary
 const tiles=ids.get('mx-tiles'),sm=state.portfolio.summary.total;
 assert.strictEqual(tiles.children.length,6);
 const tileText=tiles.text;assert(tileText.includes('Patrimonio total')&&tileText.includes(fmt(sm.equity)),tileText);
 for(const label of ['Efectivo disponible','Capital invertido','Margen utilizado','Resultado realizado','Resultado no realizado'])assert(tileText.includes(label),label);
 const realized=tiles.children[4].children[1];assert.strictEqual(realized.attrs.class,sm.realized<0?'neg':sm.realized>0?'pos':'neutral');
 assert(ids.get('mx-valuation-note').textContent.includes('Libros cuadran'),ids.get('mx-valuation-note').textContent);
 assert(ids.get('mx-equity-svg').children.length>0&&ids.get('mx-equity-note').textContent.includes('valoraciones guardadas'),'equity curve from stored valuations');
 // --- positions table: every open position of both markets
 const body=ids.get('mx-pos-body'),pos=state.portfolio.positions.slice().sort((a,b)=>a.market.localeCompare(b.market)||String(a.opened_at).localeCompare(String(b.opened_at)));
 assert.strictEqual(body.children.length,pos.length);assert(pos.length>=2);
 const head=ids.get('mx-pos-head').text;for(const h of ['Activo','Mercado','Dirección','Apertura','Cantidad','Nominal','Entrada','Valoración','Margen','Stop','Take-profit','G/P no realizada','G/P %','Comisiones','Financiación'])assert(head.includes(h),h);
 pos.forEach((p,i)=>{const tr=body.children[i],cells=tr.children;assert.strictEqual(cells[0].textContent,p.symbol);
  assert.strictEqual(cells[1].textContent,p.market==='spot'?'Spot':'Futuros');
  const expected=!p.reliable?'neutral':p.unrealized>0?'pos':p.unrealized<0?'neg':'neutral';assert.strictEqual(cells[11].attrs.class,expected,p.symbol);
  assert(cells[12].attrs.title.includes('sobre'),'percentage states its base');assert(cells[13].textContent.includes('cierre est.'),'paid vs estimated closing costs');});
 // --- selecting a position shows its asset and its operations on the chart
 const open=pos.find(p=>p.market==='futures'&&p.symbol==='AAA_USDT');assert(open,'open futures position');
 const row=body.children[pos.indexOf(open)];calls.length=0;row.events.click();await tick();
 const chartCall=calls.find(c=>c.path.startsWith('/api/mexc/chart'));assert(chartCall&&chartCall.path.includes('symbol=AAA_USDT')&&chartCall.path.includes('market=futures'),JSON.stringify(calls));
 const svg=ids.get('mx-chart');assert.strictEqual(count(svg,'rect')>=chartOpen.candles.length*2,true,'candles + volume bars');assert(count(svg,'path')===chartOpen.markers.length);
 assert(count(svg,'line')>chartOpen.levels.length,'grid + entry/stop/take lines');
 assert(svg.text.includes('Entrada')&&svg.text.includes('Stop')&&svg.text.includes('Take-profit'),'levels labelled');
 const prices=ids.get('mx-prices').text;for(const k of ['Último precio','Precio justo','Valoración de salida','Actualizado'])assert(prices.includes(k),k);
 assert(ids.get('mx-chart-title').textContent.includes('AAA_USDT'));assert(ids.get('mx-chart-note').textContent.includes('api.mexc.com'));
 // --- a closed trade shows entry and exit markers
 ids.get('mx-symbol').events.change({target:{value:'futures|BTC_USDT'}});await tick();
 assert.strictEqual(count(ids.get('mx-chart'),'path'),2,'entry and exit markers of the closed BTC trade');
 // --- stale data: last valuation kept, neutral colour, warning
 const stale=JSON.parse(JSON.stringify(state));for(const p of stale.portfolio.positions){p.reliable=false;p.quote_age_s=300;}
 stale.portfolio.summary.stale_positions=stale.portfolio.positions.length;stale.portfolio.summary.valuation_complete=false;
 liveState=stale;context.PaperTerminal.render(stale);
 const sb=ids.get('mx-pos-body');for(const tr of sb.children){assert.strictEqual(tr.children[11].attrs.class,'neutral');assert(tr.children[7].textContent.includes('antiguo'));}
 assert(ids.get('mx-valuation-note').textContent.includes('Datos antiguos')&&ids.get('mx-valuation-note').warn,'stale warning');
 liveState=JSON.parse(JSON.stringify(state));context.PaperTerminal.render(liveState);
 // --- animation reflects received changes only: identical data -> no flash; a changed value -> flash on that tile only
 context.PaperTerminal.render(liveState);
 assert(ids.get('mx-tiles').children.every(tl=>!String(tl.attrs.class).includes('flash')),'No flash when nothing changed');
 const changed=JSON.parse(JSON.stringify(state));changed.portfolio.summary.total.equity=state.portfolio.summary.total.equity+1.23;
 context.PaperTerminal.render(changed);
 const flashed=ids.get('mx-tiles').children.filter(tl=>String(tl.attrs.class).includes('flash'));
 assert.strictEqual(flashed.length,1,'Only the changed tile flashes');assert(flashed[0].text.includes('Patrimonio'));
 context.PaperTerminal.render(liveState);
 // --- offline (after a restart, before observation): positions shown as recorded, not valued, with an explicit note
 const off=JSON.parse(JSON.stringify(state));for(const p of off.portfolio.positions){p.reliable=false;p.unrealized=null;p.pct=null;p.valuation_price=null;p.quote_age_s=null;}
 off.portfolio.summary.offline_markets=['spot','futures'];off.portfolio.summary.stale_positions=off.portfolio.positions.length;off.portfolio.summary.valuation_complete=false;
 context.PaperTerminal.render(off);
 assert(ids.get('mx-valuation-note').textContent.includes('Sin cotizaciones')&&ids.get('mx-valuation-note').textContent.includes('Iniciar observación'));
 for(const tr of ids.get('mx-pos-body').children){assert.strictEqual(tr.children[11].textContent,'—');assert.strictEqual(tr.children[11].attrs.class,'neutral');}
 context.PaperTerminal.render(liveState);
 // --- assets: observed vs operable vs neural coverage, filters
 const total=state.assets.length;assert.strictEqual(ids.get('mx-assets').children.length,total);
 assert(ids.get('mx-assets-count').textContent.includes('con cobertura neuronal'));
 ids.get('mx-asset-filter').events.change({target:{value:'neural'}});
 assert.strictEqual(ids.get('mx-assets').children.length,state.assets.filter(a=>a.neural_covered).length);
 ids.get('mx-asset-filter').events.change({target:{value:'all'}});
 // --- controls: main actions exist in Mercado, stop explains consequences and confirms
 const actions=lists['[data-mexc-action]'].map(b=>b.dataset.mexcAction);for(const a of ['observe','start_all','pause_all'])assert(actions.includes(a),a);
 assert(/no se ejecutan/.test(html)&&html.includes('No se abre ninguna posición nueva')&&html.includes('No se reanuda sola'),'stop dialog states exact consequences');
 calls.length=0;ids.get('mx-stop').events.click();assert.strictEqual(ids.get('mx-stop-dialog').open,true);
 await ids.get('mx-stop-confirm').events.click();await tick();
 const stopCall=calls.find(c=>c.path.startsWith('/api/mexc/control'));assert(stopCall&&stopCall.method==='POST'&&stopCall.body.action==='stop_all');
 assert(ids.get('mx-action-result').textContent.includes('Sesión detenida'));
 calls.length=0;await ids.get('mx-shutdown').events.click();await tick();
 assert(calls.some(c=>c.path==='/api/mexc/prepare-shutdown'&&c.method==='POST'));assert(ids.get('mx-action-result').textContent.includes('Cierre seguro preparado'));
 // --- learning and universe panels
 const learn=ids.get('mx-learning-summary').text;for(const k of ['Habilitado','Último ciclo','Último entrenamiento','Motivo de aceptación o rechazo','Datos nuevos y requisitos','Versión vigente (publicada)','Qué política decide','Criterios de publicación','Entrenar no garantiza mejorar','NO la selecciona para operar'])assert(learn.includes(k),k);
 assert(ids.get('mx-universe-counts').children.length>=1&&ids.get('mx-universe-form').children.length>5);
 // --- crypto brain: real network from the inspected forecast
 calls.length=0;context.PaperTerminal.brainVisible(true);await tick();
 assert(calls.some(c=>c.path.startsWith('/api/mexc/inspect')&&c.method==='GET'));
 const brain=ids.get('mx-brain-svg');assert.strictEqual(count(brain,'circle'),12+16+8+1);
 const net=inspect.network.long_net;assert(brain.text.includes(net.inputs[0].name));
 assert(ids.get('mx-brain-note').textContent.includes('Modelo en sombra'));assert(ids.get('mx-brain-note').textContent.includes('No hay animación'));
 assert(ids.get('mx-brain-roles').text.includes('Cerebro de acciones')&&ids.get('mx-brain-roles').text.includes('No corresponde a ninguna política de MEXC'));
 lists['[data-mx-target]'].find(b=>b.dataset.mxTarget==='short_net').events.click();await tick();assert.strictEqual(count(ids.get('mx-brain-svg'),'circle'),37);
 // --- logout cleanup
 P.clear();assert.strictEqual(ids.get('mx-pos-body').children.length,0);assert.strictEqual(ids.get('mx-tiles').children.length,0);
 console.log('terminal UI DOM: OK');
})().catch(e=>{console.error(e);process.exit(1);});
