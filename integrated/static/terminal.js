'use strict';
// MEXC operations terminal (Mercado): summary, candles with real executions, open positions, assets, universe, learning, crypto brain.
// SIMULATED local execution only. Every number shown comes from the server state (ledger-derived); nothing is generated here.
(()=>{
const NS='http://www.w3.org/2000/svg';
let S=null,sel={market:null,symbol:null,pinned:false},range='6h',chartData=null,chartAt=0,chartKey='',equity=null,equityAt=0,equityKey='',
 inspectData=null,inspectAt=0,inspectKey='',target='long_net',prev={},visibleBrain=false,assetFilter='all',assetText='';
const t=v=>v==null||v===''?'—':String(v);
const num=(v,d=2)=>v==null?'—':Number(v).toLocaleString('es-MX',{minimumFractionDigits:d,maximumFractionDigits:d});
const sgn=(v,d=2)=>v==null?'—':(Number(v)>0?'+':'')+num(v,d);
const cls=v=>v==null?'neutral':Number(v)>0?'pos':Number(v)<0?'neg':'neutral';
const when=v=>{if(!v)return '—';const d=new Date(v);return isNaN(d)?String(v):d.toLocaleString('es-MX',{timeZone:'America/Mexico_City',hour12:false});};
const hm=v=>{if(!v)return '—';const d=new Date(v);return isNaN(d)?'—':d.toLocaleTimeString('es-MX',{timeZone:'America/Mexico_City',hour12:false});};
const pct=x=>x==null?'—':(Number(x)*100).toFixed(1)+' %';
function el(tag,attrs,...kids){const n=document.createElement(tag);for(const[k,v]of Object.entries(attrs||{})){if(k==='text')n.textContent=v;else if(k.startsWith('on'))n.addEventListener(k.slice(2),v);else if(v!==false&&v!=null)n.setAttribute(k,v===true?'':v);}for(const k of kids)if(k!=null)n.append(k);return n;}
function sv(tag,attrs,...kids){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs||{})){if(k==='text')n.textContent=v;else if(v!=null)n.setAttribute(k,String(v));}for(const k of kids)if(k!=null)n.append(k);return n;}
function rows(id,list,cells,empty,cols){const body=$(id);body.replaceChildren(...(list.length?list.map(x=>{const r=cells(x);const tr=el('tr',r.attrs||{});for(const c of r.cells)tr.append(c instanceof Node?c:el('td',{text:t(c)}));return tr;}):[el('tr',{},el('td',{colspan:cols,text:empty}))]));}
const cell=(text,klass,title)=>el('td',{text:t(text),class:klass||false,title:title||false});
const age=s=>s==null?null:Math.round(Number(s));

// ---- controls / status ------------------------------------------------------------------------------------
function renderStatus(){
 const m=S.markets,badge=$('mx-mode-badge');
 const active=['spot','futures'].filter(k=>m[k].entries),exits=['spot','futures'].filter(k=>m[k].session&&!m[k].entries);
 badge.textContent=active.length?'OPERANDO · SIMULADO':exits.length?'SOLO SALIDAS':S.observing?'OBSERVANDO':'APAGADO';
 badge.classList.toggle('on',!!active.length);
 const line=(k,txt)=>[el('dt',{text:k}),el('dd',{text:txt})];
 const dec=k=>{const d=m[k].decider||{};return d.policy==='neural'?`Neuronal ${t(d.version)} (experimental)`+(d.loaded?'':' · NO CARGADO'):'Reglas mexc-rules-v1';};
 const sess=k=>m[k].entries?'entradas y salidas activas':m[k].session?'solo gestión de salidas (entradas pausadas)':'sesión detenida';
 const L=S.learning||{},lr=L.last_run;
 $('mx-status').replaceChildren(...line('Observación',`${S.observing?'activa':'pausada'} · último ciclo ${hm(S.last_poll)}`+(S.universe&&S.universe.bulk?' · universo descubierto (lecturas masivas públicas)':'')),
  ...line('Spot',`${sess('spot')} · decide: ${dec('spot')}`),...line('Futuros',`${sess('futures')} · decide: ${dec('futures')}`),
  ...line('Aprendizaje',L.phase?L.phase+(lr?` · última ejecución: ${lr.status} (${hm(lr.finished_at)})`:''):'—'),
  ...line('Cerebro visual',`${S.brain&&S.brain.model} — no decide en MEXC; el cerebro cripto está en la vista Cerebro`));
 const holds=['spot','futures'].filter(k=>m[k].hold&&m[k].hold.hold).map(k=>`${k}: ${t(m[k].hold.reason)}`);
 $('mx-blockers').replaceChildren(...[].concat(m.spot.blockers||[],m.futures.blockers||[]).filter((x,i,a)=>a.indexOf(x)===i).map(b=>el('li',{class:'fail',text:b})),...holds.map(h=>el('li',{class:'warn',text:'Pausa del propietario vigente — '+h})));
 $('mx-errors').textContent=(S.errors&&S.errors.length)?'Errores: '+S.errors.join(' | '):'Sin errores de datos en el último ciclo.';
 const ar=S.action_report;if(ar)$('mx-action-result').textContent=Object.entries(ar).map(([k,v])=>`${k}: ${v}`).join(' · ');
 const warn=$('mx-release-warning');warn.hidden=!!S.release;
}

// ---- economic summary ----------------------------------------------------------------------------------
function tile(key,label,value,klass,basis,sub){
 const old=prev[key],changed=old!==undefined&&old!==value;prev[key]=value;
 return el('div',{class:'mx-tile'+(changed?' flash':''),title:basis||false},el('span',{text:label}),el('strong',{text:value,class:klass||false}),el('small',{text:sub||''}));
}
function renderSummary(){
 const P=S.portfolio,sm=P.summary,tt=sm.total,stale=sm.stale_positions>0;
 const base=sm.basis||{};
 $('mx-tiles').replaceChildren(
  tile('eq','Patrimonio total (USDT)',num(tt.equity),'',base.equity,`capital inicial ${num(tt.initial)} · ${tt.return_pct==null?'—':sgn(tt.return_pct,3)+' %'}`),
  tile('cash','Efectivo disponible',num(tt.cash_available),'','efectivo spot libre + billetera de futuros no comprometida como margen','spot y futuros: libros separados, sin duplicar'),
  tile('inv','Capital invertido (spot)',num(tt.invested_capital),'','costo de las tenencias spot abiertas incluyendo comisión de entrada','comprar no es perder: es inversión'),
  tile('mar','Margen utilizado (futuros)',num(tt.margin_used),'',base.margin,'parte de la billetera; no es ganancia'),
  tile('rea','Resultado realizado',sgn(tt.realized,4),cls(tt.realized),base.realized,'cobrado/pagado: incluye comisiones'),
  tile('unr','Resultado no realizado',sgn(tt.unrealized,4),cls(stale&&!sm.valued?null:tt.unrealized),'valoración de salida neta de comisión de cierre; todavía no es dinero cobrado',stale?`${sm.stale_positions} posición(es) con cotización antigua`:'cotizaciones vigentes'));
 const note=$('mx-valuation-note');
 note.textContent=sm.positions_count?((sm.offline_markets||[]).length?`Sin cotizaciones: ${(sm.offline_markets||[]).join(' y ')} muestra(n) las posiciones tal como están en el libro; sin observación no se valoran ni se gestionan stop, take-profit ni salidas. Pulsa «Iniciar observación». `:'')+(stale?`Datos antiguos: se conserva la última valoración (la más antigua ${when(sm.oldest_valuation_at)}); no se inventan movimientos. `:`Valoración actualizada ${when(sm.oldest_valuation_at)}. `)+`Libros ${sm.accounting_ok?'cuadran':'NO cuadran: revisar'}.`:'Sin posiciones abiertas. '+`Libros ${sm.accounting_ok?'cuadran':'NO cuadran: revisar'}.`;
 note.classList.toggle('warn',stale||!sm.accounting_ok);
 const key=P.last_sample&&P.last_sample.at;
 if(key!==equityKey&&Date.now()-equityAt>15000)loadEquity(key);
}
async function loadEquity(key){
 equityAt=Date.now();equityKey=key;
 try{equity=await api('/api/mexc/equity?hours=24');drawEquity();}catch(e){$('mx-equity-note').textContent='Historial no disponible: '+e.message;}
}
function drawEquity(){
 const svg=$('mx-equity-svg'),pts=(equity&&equity.points)||[];svg.replaceChildren();
 const W=600,H=110;svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
 if(pts.length<2){svg.append(sv('text',{x:10,y:55,fill:'currentColor','font-size':12,text:'La curva aparece cuando hay al menos dos valoraciones guardadas.'}));$('mx-equity-note').textContent='';return;}
 const xs=pts.map(p=>Date.parse(p.at)),ys=pts.map(p=>p.equity),init=S.portfolio.summary.total.initial;
 const lo=Math.min(...ys,init),hi=Math.max(...ys,init),span=hi-lo||1,x0=xs[0],x1=xs[xs.length-1]||x0+1;
 const X=x=>8+(x-x0)/((x1-x0)||1)*(W-16),Y=y=>H-14-(y-lo)/span*(H-28);
 svg.append(sv('line',{x1:8,x2:W-8,y1:Y(init),y2:Y(init),stroke:'currentColor','stroke-dasharray':'4 4',opacity:.4}),
  sv('polyline',{points:pts.map((p,i)=>`${X(xs[i]).toFixed(1)},${Y(p.equity).toFixed(1)}`).join(' '),fill:'none',stroke:ys[ys.length-1]>=init?'var(--green)':'var(--danger)','stroke-width':1.8}),
  sv('text',{x:10,y:11,fill:'currentColor','font-size':10,text:`máx ${num(hi,4)}`}),sv('text',{x:10,y:H-3,fill:'currentColor','font-size':10,text:`mín ${num(lo,4)} · línea punteada: capital inicial ${num(init)}`}));
 $('mx-equity-note').textContent=`${pts.length} valoraciones guardadas (24 h) · ${when(pts[0].at)} → ${when(pts[pts.length-1].at)}`;
}

// ---- positions table ------------------------------------------------------------------------------------
function renderPositions(){
 const list=S.portfolio.positions.slice().sort((a,b)=>a.market.localeCompare(b.market)||String(a.opened_at).localeCompare(String(b.opened_at)));
 $('mx-pos-head').replaceChildren(el('tr',{},...['Activo','Mercado','Dirección','Apertura','Cantidad','Nominal (USDT)','Entrada','Valoración (salida)','Margen · apal.','Stop','Take-profit','G/P no realizada (USDT)','G/P %','Comisiones','Financiación'].map(h=>el('th',{text:h}))));
 rows('mx-pos-body',list,p=>{
  const stale=!p.reliable,k=stale?'neutral':cls(p.unrealized);
  const active=sel.symbol===p.symbol&&sel.market===p.market;
  return {attrs:{class:'mx-row'+(active?' selected':''),tabindex:'0','data-symbol':p.symbol,onclick:()=>choose(p.market,p.symbol,true),onkeydown:e=>{if(e.key==='Enter')choose(p.market,p.symbol,true);}},cells:[
   cell(p.symbol),cell(p.market==='spot'?'Spot':'Futuros'),cell(p.direction==='long'?'Largo':'Corto'),cell(when(p.opened_at)),cell(p.dust?p.qty+' · residuo no vendible':p.qty,p.dust?'neutral':'',p.dust?'Por debajo del mínimo de venta de MEXC: sigue en el libro y en el patrimonio, no genera órdenes':false),cell(num(p.nominal,4)),cell(num(p.entry_price,6)),
   cell(p.valuation_price==null?'sin precio':num(p.valuation_price,6)+(stale?' · antiguo '+age(p.quote_age_s)+' s':''),stale?'neutral':'',p.valuation_basis+' · actualizado '+when(p.valuation_at)),
   cell(p.margin==null?'—':`${num(p.margin,4)} · x${p.leverage}`),cell(t(p.stop)),cell(t(p.take)),
   cell(p.unrealized==null?'—':sgn(p.unrealized,4),k,'Bruta '+t(p.unrealized_gross)),cell(p.pct==null?'—':sgn(p.pct,2)+' %',k,p.pct_base+(p.pct_nominal==null?'':` · sobre nominal: ${sgn(p.pct_nominal,2)} %`)),
   cell(`pagadas ${num(p.fees_paid,6)} · cierre est. ${num(p.close_fee_estimated,6)}`,'','Pagadas: ya descontadas del libro. Cierre estimado: aún no pagada; se descuenta de la ganancia mostrada.'),
   cell(p.funding_paid==null?'n/a':sgn(p.funding_paid,6))]};},'Sin operaciones simuladas abiertas',15);
 const stale=list.filter(p=>!p.reliable).length;
 $('mx-pos-note').textContent=list.length?`${list.length} posición(es). Verde = ganancia, rojo = pérdida, gris = sin valoración fiable (cotización antigua o ausente). Selecciona una fila para ver su activo y sus operaciones en la gráfica.`+(stale?` ${stale} sin valoración vigente.`:''):'Cuando exista una posición simulada aparecerá aquí y se actualizará con cada dato válido, sin recargar la página.';
}

// ---- chart --------------------------------------------------------------------------------------------------
function choose(market,symbol,pinned){sel={market,symbol,pinned:!!pinned};chartAt=0;chartKey='';const s=$('mx-symbol');if(s)s.value=market+'|'+symbol;renderPositions();loadChart();}
function renderSymbols(){
 const opts=new Map();
 for(const p of S.portfolio.positions)opts.set(p.market+'|'+p.symbol,`${p.symbol} · ${p.market==='spot'?'spot':'futuros'} · posición`);
 for(const a of S.assets)if(!opts.has(a.market+'|'+a.symbol))opts.set(a.market+'|'+a.symbol,`${a.symbol} · ${a.market==='spot'?'spot':'futuros'}`);
 const key=[...opts.keys()].join(',');const s=$('mx-symbol');
 if(s.dataset.key!==key){s.dataset.key=key;s.replaceChildren(...[...opts].map(([v,l])=>el('option',{value:v,text:l})));}
 if(!sel.symbol||!opts.has(sel.market+'|'+sel.symbol)){const first=[...opts.keys()][0];if(first){const[m,sy]=first.split('|');sel={market:m,symbol:sy,pinned:false};chartAt=0;}}
 if(sel.symbol)s.value=sel.market+'|'+sel.symbol;
}
async function loadChart(){
 if(!sel.symbol)return;const key=`${sel.market}|${sel.symbol}|${range}`;chartKey=key;chartAt=Date.now();
 try{const d=await api(`/api/mexc/chart?market=${sel.market}&symbol=${encodeURIComponent(sel.symbol)}&range=${range}`);if(chartKey===key){chartData=d;drawChart();}}
 catch(e){$('mx-chart-note').textContent='Gráfica no disponible: '+e.message;}
}
function priceLine(label,value,basis){return el('div',{class:'mx-price'},el('span',{text:label}),el('strong',{text:value==null?'—':num(value,6)}),el('small',{text:basis||''}));}
function drawChart(){
 const d=chartData,svg=$('mx-chart');if(!d)return;svg.replaceChildren();
 const W=640,H=420,L=6,R=70,T=10,B=24,VOL=64,PH=H-T-B-VOL-6,PW=W-L-R;svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
 const cs=d.candles;
 const pos=S.portfolio.positions.find(p=>p.symbol===d.symbol&&p.market===d.market);
 const q=d.prices,ageS=pos&&pos.quote_age_s;
 $('mx-prices').replaceChildren(priceLine('Último precio',q.last,q.last_basis),priceLine('Precio justo',q.fair,d.market==='futures'?'base de stop y take-profit; también del margen':'no existe en spot'),
  priceLine('Valoración de salida',pos?pos.valuation_price:(d.market==='futures'?q.bid:q.bid),pos?pos.valuation_basis:'bid del libro (referencia de venta)'),
  el('div',{class:'mx-price'},el('span',{text:'Actualizado'}),el('strong',{text:hm(q.quote_at),class:ageS!=null&&ageS>90?'neg':false}),el('small',{text:`cotización · barras hasta ${hm(d.last_bar_close_at)} · gráfica ${hm(d.generated_at)}`})));
 if(!cs.length){svg.append(sv('text',{x:20,y:60,fill:'currentColor','font-size':14,text:'Sin barras guardadas para este activo y rango todavía.'}));$('mx-chart-note').textContent=d.source;analysis(d,null);return;}
 const t0=cs[0][0],step=d.candle_minutes*60000,t1=cs[cs.length-1][0]+step,X=x=>L+(x-t0)/(t1-t0)*PW;
 const levels=d.levels.flatMap(l=>[l.entry,l.stop,l.take,l.liquidation]).filter(v=>v!=null);
 let lo=Math.min(...cs.map(c=>c[3])),hi=Math.max(...cs.map(c=>c[2]));const mid=(lo+hi)/2,near=v=>Math.abs(v-mid)/mid<0.15;
 for(const v of levels)if(near(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);}
 for(const m of d.markers)if(near(m.price)){lo=Math.min(lo,m.price);hi=Math.max(hi,m.price);}
 const pad=(hi-lo)*0.06||hi*0.001;lo-=pad;hi+=pad;const Y=v=>T+(hi-v)/(hi-lo)*PH,vmax=Math.max(...cs.map(c=>c[5]))||1;
 for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4,y=Y(v);svg.append(sv('line',{x1:L,x2:L+PW,y1:y,y2:y,stroke:'currentColor',opacity:.12}),sv('text',{x:L+PW+4,y:y+3,fill:'currentColor','font-size':10,opacity:.8,text:num(v,v<10?4:2)}));}
 const bw=Math.max(1,PW/cs.length*0.68);
 for(const c of cs){const up=c[4]>=c[1],col=up?'var(--green)':'var(--danger)',x=X(c[0]+step/2);
  svg.append(sv('line',{x1:x,x2:x,y1:Y(c[2]),y2:Y(c[3]),stroke:col,'stroke-width':1}),
   sv('rect',{x:x-bw/2,y:Math.min(Y(c[1]),Y(c[4])),width:bw,height:Math.max(1,Math.abs(Y(c[1])-Y(c[4]))),fill:col}),
   sv('rect',{x:x-bw/2,y:H-B-c[5]/vmax*VOL,width:bw,height:c[5]/vmax*VOL,fill:col,opacity:.35}));}
 for(const l of d.levels){
  for(const[name,v,color,dash]of [['Entrada',l.entry,'var(--blue)','6 4'],['Stop',l.stop,'var(--danger)','6 4'],['Take-profit',l.take,'var(--green)','6 4'],['Liquidación est.',l.liquidation,'var(--amber)','2 4']]){
   if(v==null||v<lo||v>hi)continue;svg.append(sv('line',{x1:L,x2:L+PW,y1:Y(v),y2:Y(v),stroke:color,'stroke-dasharray':dash,'stroke-width':1.2}),sv('text',{x:L+4,y:Y(v)-3,fill:color,'font-size':10,text:`${name} ${num(v,v<10?4:2)}`}));}}
 if(q.last!=null&&q.last>=lo&&q.last<=hi)svg.append(sv('line',{x1:L,x2:L+PW,y1:Y(q.last),y2:Y(q.last),stroke:'currentColor','stroke-width':1,opacity:.55}),sv('rect',{x:L+PW,y:Y(q.last)-8,width:R-2,height:16,fill:'var(--panel)',stroke:'currentColor',opacity:.9}),sv('text',{x:L+PW+4,y:Y(q.last)+4,fill:'currentColor','font-size':10,text:num(q.last,q.last<10?4:2)}));
 for(const m of d.markers){if(m.t<t0-step||m.price<lo||m.price>hi)continue;const x=X(Math.max(t0,m.t)),y=Y(m.price),up=m.action==='entrada';
  const color=up?(m.direction==='short'?'var(--danger)':'var(--green)'):'var(--amber)';
  svg.append(sv('path',{d:up?`M${x},${y-9} l7,13 h-14 z`:`M${x},${y+9} l7,-13 h-14 z`,fill:color,stroke:'var(--bg)','stroke-width':1},sv('title',{text:`${up?'Entrada':'Salida'} ${m.direction==='long'?'larga':'corta'} · ${num(m.price,6)} · cant. ${m.qty} · comisión ${num(m.fee,6)}${up?'':' · resultado '+sgn(m.realized,4)} · ${when(m.at)} · ${t(m.origin)}`})));}
 for(let i=0;i<=4;i++){const x=L+PW*i/4,tm=t0+(t1-t0)*i/4;svg.append(sv('text',{x:Math.min(x,W-R-40),y:H-8,fill:'currentColor','font-size':10,opacity:.8,text:hm(tm)}));}
 $('mx-chart-title').textContent=`${d.symbol} · ${d.market==='spot'?'Spot':'Futuros'} · velas de ${d.candle_minutes} min`;
 $('mx-chart-note').textContent=`${d.source}. ▲ entradas simuladas, ▼ salidas simuladas (pasa el cursor para ver precio, cantidad, comisión y resultado). Líneas: entrada, stop y take-profit de la posición abierta; stop y take-profit se activan con el precio justo en futuros y con el bid en spot. Rango ${range}; ${d.markers.length} ejecución(es) en el rango. ${d.markers.length||d.levels.length?'':'Sin operaciones de este activo en el rango.'}`;
 for(const b of document.querySelectorAll('[data-mx-range]'))b.classList.toggle('selected',b.dataset.mxRange===range);
 analysis(d,{W,L,R,T,PH,PW,lo,hi,X,step,bw,t0,t1});
}
// «Análisis del bot»: same response, same scale and same candle positions as the chart above (see analysis.js).
function analysis(d,g){
 const A=globalThis.PaperAnalysis,svg=$('mx-an-chart');if(!A||!svg)return;
 const fmt=v=>num(v,Math.abs(v)<10?4:2),dec=(S&&S.markets&&S.markets[d.market]&&S.markets[d.market].decider)||{};
 const policy=dec.policy==='neural'?{id:'mexc-rules-v1',decides:false,text:`el candidato neuronal ${t(dec.version)}`}:{id:'mexc-rules-v1',decides:true};
 const cfg=(S&&S.config)||{},pol=(S&&S.policy)||{},fut=d.market==='futures',asset=((S&&S.assets)||[]).find(x=>x.symbol===d.symbol&&x.market===d.market);
 const bid=asset&&asset.bid!=null?Number(asset.bid):null,ask=asset&&asset.ask!=null?Number(asset.ask):null;
 const spreadBps=bid&&ask?(ask-bid)/((ask+bid)/2)*1e4:(asset&&asset.spread_bps!=null?Number(asset.spread_bps):null);
 const PR=A.POLICY_RULES,strategy={market:fut?'MEXC futuros (simulación local)':'MEXC spot (simulación local)',policyId:'mexc-rules-v1',spreadBps,
  params:{retBars:pol.return_bars??PR.retBars,rangeBars:pol.range_bars??PR.rangeBars,maxRange:Number(pol.max_range??PR.maxRange),maxSpreadBps:Number(pol.max_spread_bps??PR.maxSpreadBps),
   cooldownMin:pol.cooldown_minutes??PR.cooldownMin,minHoldRev:pol.min_hold_for_reversal_minutes??PR.minHoldRev,stopPct:Number(cfg.stop_loss_pct),takePct:Number(cfg.take_profit_pct),
   maxHold:Number(cfg.max_hold_minutes),allowShort:fut&&!!(cfg.futures&&cfg.futures.allow_short)},
  extraEntry:fut?[['Apalancamiento',`${t(cfg.futures&&cfg.futures.leverage)}× (configuración de riesgo)`,'']]:[['Dirección','spot: solo compras (largos)','']],
  trigger:fut?'stop y objetivo se activan con el precio justo':'stop y objetivo se activan con el bid',
  decision:asset&&asset.decision?{text:asset.decision,reasons:asset.decision_reasons||[],at:asset.decision_at}:null,
  costRT:2*0.0005+2*0.0002,costNote:'comisión taker 0,05 % por lado + 2 pb por lado supuestos de spread y deslizamiento'};
 const common={market:'mx',strategy,rules:$('mx-an-rules'),botEma:d.bot_ema&&d.bot_ema.points,svg,left:$('mx-chart'),legend:$('mx-an-legend'),hover:$('mx-an-hover'),note:$('mx-an-note'),sub:$('mx-an-sub'),symbol:d.symbol,policy,
  candleMinutes:d.candle_minutes,oneMinute:d.candle_minutes===1,fmt,timeLabel:v=>when(v)};
 if(!g){A.render('mx',Object.assign(common,{geom:{W:640,L:6,R:70,T:10,PH:316},candles:[],empty:'Datos insuficientes: sin barras guardadas para este activo y rango todavía.'}));return;}
 const cs=d.candles,closeAt=d.last_bar_close_at?Date.parse(d.last_bar_close_at):null,last=cs[cs.length-1];
 const forming=closeAt!=null&&last[0]+g.step>closeAt?cs.length-1:-1;   // aggregated candle whose period has not ended yet
 const levels=[];for(const l of d.levels)for(const[name,v,color,dash]of [['Entrada',l.entry,'var(--blue)','6 4'],['Stop',l.stop,'var(--danger)','6 4'],['Objetivo',l.take,'var(--green)','6 4'],['Liquidación est.',l.liquidation,'var(--amber)','2 4']])if(v!=null)levels.push({name,value:v,color,dash});
 const markers=d.markers.filter(m=>m.t>=g.t0-g.step).map(m=>{const up=m.action==='entrada';return {x:g.X(Math.max(g.t0,m.t)),price:m.price,up,
  color:up?(m.direction==='short'?'var(--danger)':'var(--green)'):'var(--amber)',title:`${up?'Entrada':'Salida'} ${m.direction==='long'?'larga':'corta'} · ${num(m.price,6)} · cant. ${m.qty} · ${when(m.at)}`};});
 const xTicks=[];for(let i=0;i<=4;i++)xTicks.push({x:Math.min(g.L+g.PW*i/4,g.W-g.R-40),label:hm(g.t0+(g.t1-g.t0)*i/4)});
 A.render('mx',Object.assign(common,{geom:{W:g.W,L:g.L,R:g.R,T:g.T,PH:g.PH},lo:g.lo,hi:g.hi,bw:g.bw,forming,levels,markers,last:d.prices.last,xTicks,
  candles:cs.map(c=>({t:c[0],o:c[1],h:c[2],l:c[3],c:c[4],v:c[5],x:g.X(c[0]+g.step/2)}))}));
}

// ---- assets / universe --------------------------------------------------------------------------------------
function renderAssets(){
 const f=assetFilter,q=assetText.trim().toUpperCase();
 let list=S.assets.filter(a=>(f==='all'||(f==='operable'&&a.operable)||(f==='blocked'&&!a.operable)||(f==='held'&&a.held)||(f==='neural'&&a.neural_covered))&&(!q||a.symbol.includes(q)));
 list=list.slice().sort((a,b)=>Number(b.held)-Number(a.held)||Number(b.operable)-Number(a.operable)||(b.volume24||0)-(a.volume24||0));
 const total=S.assets.length;
 $('mx-assets-count').textContent=`${list.length} de ${total} observados · ${S.assets.filter(a=>a.operable).length} operables · ${S.assets.filter(a=>a.neural_covered).length} con cobertura neuronal`;
 rows('mx-assets',list.slice(0,200),a=>{
  const probs=a.probabilities?Object.entries(a.probabilities).map(([k,v])=>`${k==='long_net'?'largo':'corto'} ${pct(v)}${a.thresholds&&a.thresholds[k]!=null?' (umbral '+pct(a.thresholds[k])+')':' (sin umbral)'}`).join(' · '):'—';
  return {attrs:{class:'mx-row'+(sel.symbol===a.symbol&&sel.market===a.market?' selected':''),tabindex:'0',onclick:()=>choose(a.market,a.symbol,true),onkeydown:e=>{if(e.key==='Enter')choose(a.market,a.symbol,true);}},cells:[
   cell(a.symbol),cell(a.market==='spot'?'Spot':'Futuros'),cell(a.status,a.held?'pos':a.operable?'':'neutral',a.reasons.join(' · ')),
   cell(a.spread_bps==null?'—':num(a.spread_bps,2)+' pb'),cell(a.volume24==null?'—':num(a.volume24,0)),
   cell(a.neural_covered?'sí ('+t(a.neural_model)+')':'no',a.neural_covered?'pos':'neutral',a.neural_note||''),
   cell(a.decision?`${a.decision} · ${a.decision_policy==='mexc-rules-v1'?'reglas':a.decision_policy?'neuronal':'—'}`:'—'),
   cell((a.decision_reasons||a.reasons||[]).join(' · ')||'—'),cell(probs),cell(a.expires_at?hm(a.expires_at):'—')]};},'Sin activos con estos filtros',10);
}
function renderUniverse(){
 const U=S.universe;if(!U||!U.counts)return;
 $('mx-universe-note').textContent=U.active?`Descubrimiento automático activo · ${U.source} · actualizado ${when(U.refreshed_at)}${U.cached?' (caché; se vuelve a consultar al primer ciclo)':''}${U.error?' · ERROR: '+U.error:''}`:(U.note||'Modo manual: solo símbolos configurados.');
 rows('mx-universe-counts',['spot','futures'].filter(k=>U.counts[k]&&U.counts[k].usdt!=null),k=>{const c=U.counts[k],f=c.failed_by_filter||{};
  return {cells:[cell(k==='spot'?'Spot':'Futuros'),cell(c.discovered),cell(c.usdt),cell(c.eligible),cell(c.observed),cell(U.coverage[k].length),cell(Object.entries(f).map(([a,b])=>`${a}: ${b}`).join(' · ')||'—')]};},'Sin descubrimiento todavía',7);
 const form=$('mx-universe-form'),key=JSON.stringify(U.settings);
 if(form.dataset.key===key)return;form.dataset.key=key;const u=U.settings||{};
 const inp=(name,label,value,extra)=>el('label',{text:label},el('input',Object.assign({name,autocomplete:'off',value:value==null?'':String(value)},extra||{})));
 form.replaceChildren(el('label',{text:'Modo'},el('select',{name:'mode'},el('option',{value:'auto',text:'Automático (descubrir)',selected:u.mode==='auto'}),el('option',{value:'manual',text:'Manual (solo símbolos configurados)',selected:u.mode==='manual'}))),
  inp('max_spot','Máx. activos observados spot (1-40)',u.max_observed.spot,{inputmode:'numeric'}),inp('max_futures','Máx. activos observados futuros (1-40)',u.max_observed.futures,{inputmode:'numeric'}),
  inp('vol_spot','Volumen 24 h mínimo spot (USDT)',u.min_quote_volume.spot,{inputmode:'numeric'}),inp('vol_futures','Volumen 24 h mínimo futuros (USDT)',u.min_quote_volume.futures,{inputmode:'numeric'}),
  inp('spread_spot','Spread máximo spot (pb)',u.max_spread_bps.spot,{inputmode:'decimal'}),inp('spread_futures','Spread máximo futuros (pb)',u.max_spread_bps.futures,{inputmode:'decimal'}),
  inp('inc_spot','Incluir siempre (spot, separados por coma)',u.include.spot.join(', ')),inp('inc_futures','Incluir siempre (futuros)',u.include.futures.join(', ')),
  inp('exc_spot','Excluir (spot)',u.exclude.spot.join(', ')),inp('exc_futures','Excluir (futuros)',u.exclude.futures.join(', ')),
  el('button',{type:'submit',class:'primary',text:'Guardar universo'}));
}
function readUniverse(fd){
 const g=k=>String(fd.get(k)||'').trim(),list=k=>g(k).split(',').map(x=>x.trim().toUpperCase()).filter(Boolean),n=k=>g(k)===''?null:Number(g(k));
 return {mode:g('mode'),max_observed:{spot:n('max_spot'),futures:n('max_futures')},min_quote_volume:{spot:n('vol_spot'),futures:n('vol_futures')},
  max_spread_bps:{spot:n('spread_spot'),futures:n('spread_futures')},include:{spot:list('inc_spot'),futures:list('inc_futures')},exclude:{spot:list('exc_spot'),futures:list('exc_futures')}};
}

// ---- learning ---------------------------------------------------------------------------------------------
function renderLearning(){
 const L=S.learning;if(!L)return;
 const cr=L.criteria||{},lr=L.last_run,run=L.running,reg=L.registry||{};
 const fresh=(L.fresh_bars||{});
 const mk=L.markets||{},decide=k=>{const d=(S.markets[k].decider)||{};return d.policy==='neural'?`neuronal ${t(d.version)} (experimental${d.follow_latest?'; sigue versiones publicadas':''})`:'reglas mexc-rules-v1';};
 const wait=k=>mk[k]?`${mk[k].state}: ${mk[k].reason}`+(mk[k].next_attempt_at?` · próxima comprobación ${hm(mk[k].next_attempt_at)}`:''):'—';
 $('mx-learning-summary').replaceChildren(...[
  ['Habilitado',L.enabled===false?'NO (desactivado en el presupuesto de recursos)':'sí'+(L.wait_reason?' · '+L.wait_reason:'')],
  ['Estado',L.phase||'—'],
  ['Último ciclo',L.last_cycle_at?`${when(L.last_cycle_at)} · próximo ciclo ${hm(L.next_cycle_at)} (cada ${t(L.settings&&L.settings.cycle_seconds)} s)`:'todavía ninguno'],
  ['Entrenando ahora',run?`${run.market} desde ${hm(run.started_at)} · etapa ${run.progress&&run.progress.stage||'preparar_datos'} · proceso aparte de prioridad baja`:'nada (la observación y la gestión de salidas no se bloquean)'],
  ['Último entrenamiento',lr?`${lr.market}: ${lr.status} · ${when(lr.finished_at)} · ${lr.seconds==null?'—':lr.seconds+' s'} · filas ${t(lr.rows)} (entren. ${t(lr.train)}, valid. ${t(lr.validation)}, prueba nueva ${t(lr.test_rows)}) · símbolos ${(lr.symbols||[]).join(', ')||'—'}`:'todavía ninguno'],
  ['Motivo de aceptación o rechazo',lr?lr.reason:'—'],
  ['Datos nuevos y requisitos · futuros',['futures'].map(k=>fresh[k]?`${fresh[k].bars} de ${fresh[k].needed} barras posteriores a la última prueba examinada (${L.examined&&L.examined[k]?when(L.examined[k]):'ninguna'}). ${wait(k)}`:wait(k)).join('')],
  ['Datos nuevos y requisitos · spot',fresh.spot?`${fresh.spot.bars} de ${fresh.spot.needed} barras. ${wait('spot')}`:wait('spot')],
  ['Versión vigente (publicada)',['futures','spot'].map(k=>`${k}: ${(reg[k]&&reg[k].published)||'ninguna'}`).join(' · ')+' — «Publicada» significa que pasó los criterios y se observa en sombra; NO la selecciona para operar.'],
  ['Qué política decide',`spot: ${decide('spot')} · futuros: ${decide('futures')} — cambiar de reglas a red neuronal solo ocurre con tu selección explícita; «seguir versiones nuevas» es una opción aparte, persistente, que activas tú.`],
  ['Criterios de publicación',cr.rule+` Mínimos: ${cr.min_sealed_trades} operaciones y t ≥ ${cr.sealed_min_t} en la prueba nueva; ≥ ${cr.min_test_rows} filas nuevas.`],
  ['Nota','Entrenar no garantiza mejorar. Si ningún candidato cumple, el sistema continúa con la política seleccionada. Una posición abierta se gestiona hasta cerrarse con la política y versión que la abrió.']
 ].flatMap(([k,v])=>[el('dt',{text:k}),el('dd',{text:t(v)})]));
 const versions=['futures','spot'].flatMap(k=>((reg[k]&&reg[k].versions)||[]).map(v=>Object.assign({market:k},v))).reverse();
 rows('mx-learning-versions',versions,v=>({cells:[cell(v.market),cell(v.version),cell(v.status,v.status==='publicado'?'pos':'neutral'),cell(when(v.at)),cell(v.reason)]}),'Todavía no hay versiones generadas automáticamente',5);
 const form=$('mx-learning-form'),b=L.settings||{},key=JSON.stringify(b);if(form.dataset.key!==key){form.dataset.key=key;
  const inp=(name,label,value)=>el('label',{text:label},el('input',{name,autocomplete:'off',inputmode:'decimal',value:String(value)}));
  form.replaceChildren(el('label',{class:'check'},el('input',{type:'checkbox',name:'enabled',checked:b.enabled!==false}),' Aprendizaje automático activo'),
   inp('min_interval_hours','Horas mínimas entre entrenamientos',b.min_interval_hours),inp('train_timeout_seconds','Tiempo máximo de entrenamiento (s)',b.train_timeout_seconds),
   inp('backfill_requests_per_cycle','Peticiones públicas de histórico por ciclo',b.backfill_requests_per_cycle),inp('max_rows','Filas máximas en memoria',b.max_rows),
   inp('threads','Hilos de cálculo (1 recomendado)',b.threads),inp('history_days','Días de histórico incremental (7-30)',b.history_days),
   el('button',{type:'submit',class:'primary',text:'Guardar presupuesto de recursos'}),el('button',{type:'button',id:'mx-learning-now',text:'Comprobar datos ahora',onclick:()=>post('/api/mexc/learning',{action:'check_now'},'mx-learning-result')}));}
}

// ---- crypto brain -------------------------------------------------------------------------------------------
function renderBrain(){
 if(!S||!S.brain)return;const b=S.brain.crypto||{};
 const items=['spot','futures'].flatMap(k=>[el('dt',{text:k==='spot'?'Spot':'Futuros'}),el('dd',{text:`decide: ${S.brain.mexc_deciders[k]==='mexc-rules-v1'?'reglas mexc-rules-v1':S.brain.mexc_deciders[k]} · modelo cripto: ${b[k]&&b[k].version?b[k].version+' — '+b[k].role:'ninguno disponible'+(k==='spot'?' (historia spot insuficiente; no se usa un modelo de futuros)':'')}`})]);
 items.push(el('dt',{text:'Cerebro de acciones'}),el('dd',{text:'Antecedente de Alpaca (consulta). No corresponde a ninguna política de MEXC; está plegado más abajo.'}));
 $('mx-brain-roles').replaceChildren(...items);
 const covered=(b.futures&&b.futures.symbols)||[],sl=$('mx-brain-symbol'),key=covered.join(',');
 if(sl.dataset.key!==key){sl.dataset.key=key;sl.replaceChildren(...covered.map(s=>el('option',{value:s,text:s})));}
 if(covered.length&&!covered.includes(sl.value))sl.value=covered[0];
 if(visibleBrain&&covered.length){const k=`${sl.value}|${target}|${(S.markets.futures.forecast_recent[0]||{}).id}`;if(k!==inspectKey&&Date.now()-inspectAt>5000)loadInspect(k,sl.value);}
 else if(!covered.length){$('mx-brain-svg').replaceChildren();$('mx-brain-note').textContent=b.futures&&b.futures.error?'Modelo no cargado: '+b.futures.error:'No hay modelo cripto cargado: sin entradas ni salidas reales que mostrar. No se dibuja una red ficticia.';}
 if(visibleBrain)holo();
}
function holo(){const H=globalThis.PaperHolo;if(!H||!S||!S.markets)return;
 const fc=['spot','futures'].flatMap(k=>((S.markets[k]&&S.markets[k].forecast_recent)||[]).map(f=>Object.assign({market:k},f)));
 H.feed({forecasts:fc,net:inspectData&&inspectData.network&&inspectData.network[target],model:inspectData&&inspectData.model});
}
async function loadInspect(key,symbol){
 inspectAt=Date.now();inspectKey=key;
 try{inspectData=await api(`/api/mexc/inspect?market=futures&symbol=${encodeURIComponent(symbol)}`);drawBrain();if(visibleBrain)holo();}
 catch(e){$('mx-brain-svg').replaceChildren();$('mx-brain-note').textContent='Sin inferencia disponible: '+e.message;}
}
function drawBrain(){
 const d=inspectData;if(!d)return;const net=d.network&&d.network[target],svg=$('mx-brain-svg');svg.replaceChildren();
 if(!net){$('mx-brain-note').textContent='El paquete cargado no expone una red inspeccionable.';return;}
 const arch=net.architecture,W=900,H=470,colX=arch.map((_,i)=>130+i*(W-400)/(arch.length-1)),acts=[net.inputs.map(i=>i.standardized)].concat(net.hidden,[[net.raw_probability]]);
 const Y=(layer,i)=>{const n=arch[layer],gap=Math.min(26,(H-40)/Math.max(n,1));return H/2-(n-1)*gap/2+i*gap;};
 const maxw=Math.max(...net.weights.flat(2).map(Math.abs))||1;
 net.weights.forEach((w,l)=>w.forEach((row,i)=>row.forEach((v,j)=>{if(Math.abs(v)/maxw<0.25)return;svg.append(sv('line',{x1:colX[l],y1:Y(l,i),x2:colX[l+1],y2:Y(l+1,j),stroke:v>0?'var(--green)':'var(--danger)','stroke-width':0.6+1.4*Math.abs(v)/maxw,opacity:0.12+0.45*Math.abs(v)/maxw}));})));
 acts.forEach((layer,l)=>{const m=Math.max(...layer.map(Math.abs))||1;layer.forEach((a,i)=>svg.append(sv('circle',{cx:colX[l],cy:Y(l,i),r:6+4*Math.min(1,Math.abs(a)/m),fill:l===0?(a>=0?'var(--blue)':'var(--amber)'):'var(--violet,#a78bfa)',opacity:0.35+0.65*Math.min(1,Math.abs(a)/m),stroke:'var(--bg)'},sv('title',{text:`${l===0?net.inputs[i].name+' = '+net.inputs[i].value.toPrecision(5)+' (estandarizada '+a.toFixed(3)+')':l===acts.length-1?'salida bruta '+a.toFixed(5):'neurona '+(i+1)+' de la capa '+l+': activación '+a.toFixed(4)}`}))));});
 net.inputs.forEach((n,i)=>svg.append(sv('text',{x:colX[0]-12,y:Y(0,i)+4,'text-anchor':'end',fill:'currentColor','font-size':10,text:`${n.name} ${n.value.toPrecision(3)}`})));
 const ox=colX[arch.length-1]+16;
 [`P bruta ${net.raw_probability.toFixed(4)}`,`P calibrada ${(net.calibrated_probability*100).toFixed(2)} %`,`Umbral congelado ${net.threshold==null?'ninguno (no abre)':(net.threshold*100).toFixed(1)+' %'}`,`Horizonte ${d.model.horizon_minutes} min · caduca ${d.model.expiry_seconds} s`,`Versión ${d.model.version.slice(-16)}`].forEach((txt,i)=>svg.append(sv('text',{x:ox,y:H/2-40+i*18,fill:'currentColor','font-size':11,text:txt})));
 for(const[i,label]of ['Entradas','Capa oculta 1','Capa oculta 2','Salida'].entries())svg.append(sv('text',{x:colX[i],y:14,'text-anchor':'middle',fill:'currentColor','font-size':11,opacity:.8,text:label}));
 const f=d.forecast;
 $('mx-brain-note').textContent=`${d.role==='decide'?'Este modelo DECIDE en futuros.':'Modelo en sombra: solo pronostica; la política que decide es '+(S.brain.mexc_deciders.futures)+'.'} Inferencia real del pronóstico registrado ${when(f.at)} para ${d.symbol} (barra cerrada ${when(f.bar_close)}). ${d.note} Pesos = verde (positivo) / rojo (negativo); solo se dibujan las conexiones más fuertes. No hay animación: cada valor es el calculado por la red cargada.`;
}

// ---- actions -----------------------------------------------------------------------------------------------
async function post(path,body,out){
 try{const r=await api(path,'POST',body);$(out).textContent='Guardado.';if(r.state)S=r.state;return r;}catch(e){$(out).textContent=e.message;return null;}
}
function bind(){
 const stop=$('mx-stop'),dlg=$('mx-stop-dialog');
 stop.addEventListener('click',()=>{if(dlg.showModal)dlg.showModal();else dlg.setAttribute('open','');});
 $('mx-stop-cancel').addEventListener('click',()=>dlg.close&&dlg.close());
 $('mx-stop-confirm').addEventListener('click',async()=>{dlg.close&&dlg.close();const r=await post('/api/mexc/control',{action:'stop_all'},'mx-action-result');if(r&&r.state){PaperTerminal.render(r.state);$('mx-action-result').textContent='Sesión detenida: '+Object.entries(r.state.action_report||{}).map(([k,v])=>`${k}: ${v}`).join(' · ')+'. Las posiciones y órdenes siguen en los libros; sin sesión no se gestionan salidas.';}});
 $('mx-shutdown').addEventListener('click',async()=>{
  const r=await api('/api/mexc/prepare-shutdown','POST',{}).catch(e=>({error:e.message}));
  const rc=r&&r.receipt;$('mx-action-result').textContent=rc?`Cierre seguro preparado ${when(rc.at)}: entradas pausadas, libros copiados en ${rc.backup}. ${rc.open_positions.spot.length+rc.open_positions.futures.length} posición(es) abierta(s) conservadas. ${rc.warning} ${rc.how}`:'No se pudo preparar el cierre: '+(r&&r.error);});
 for(const b of document.querySelectorAll('[data-mx-range]'))b.addEventListener('click',()=>{range=b.dataset.mxRange;chartAt=0;loadChart();});
 $('mx-symbol').addEventListener('change',e=>{const[m,s]=e.target.value.split('|');choose(m,s,true);});
 $('mx-asset-filter').addEventListener('change',e=>{assetFilter=e.target.value;if(S)renderAssets();});
 $('mx-asset-search').addEventListener('input',e=>{assetText=e.target.value;if(S)renderAssets();});
 $('mx-universe-form').addEventListener('submit',async ev=>{ev.preventDefault();const r=await post('/api/mexc/settings',{settings:{universe:readUniverse(new FormData(ev.target))}},'mx-universe-result');if(r&&r.state){$('mx-universe-form').dataset.key='';PaperTerminal.render(r.state);}});
 $('mx-learning-form').addEventListener('submit',async ev=>{ev.preventDefault();const f=new FormData(ev.target),n=k=>Number(String(f.get(k)).replace(',','.'));
  const r=await post('/api/mexc/settings',{settings:{learning:{enabled:f.get('enabled')==='on',min_interval_hours:n('min_interval_hours'),train_timeout_seconds:n('train_timeout_seconds'),backfill_requests_per_cycle:n('backfill_requests_per_cycle'),max_rows:n('max_rows'),threads:n('threads'),history_days:n('history_days')}}},'mx-learning-result');
  if(r&&r.state){$('mx-learning-form').dataset.key='';PaperTerminal.render(r.state);}});
 for(const b of document.querySelectorAll('[data-mx-target]'))b.addEventListener('click',()=>{target=b.dataset.mxTarget;for(const o of document.querySelectorAll('[data-mx-target]'))o.classList.toggle('selected',o===b);inspectKey='';if(S)renderBrain();});
 $('mx-brain-symbol').addEventListener('change',()=>{inspectKey='';if(S)renderBrain();});
}
let bound=false;
globalThis.PaperTerminal={
 render(state){
  S=state;if(!bound){bound=true;bind();}
  if(!S.portfolio){$('mx-release-warning').hidden=false;return;}
  renderStatus();renderSummary();renderSymbols();renderPositions();renderAssets();renderUniverse();renderLearning();renderBrain();
  if(sel.symbol&&Date.now()-chartAt>10000)loadChart();
  else if(chartData&&chartData.symbol===sel.symbol)drawChart();
 },
 brainVisible(v){visibleBrain=!!v;inspectKey='';globalThis.PaperHolo&&globalThis.PaperHolo.setVisible(visibleBrain);if(S&&v)renderBrain();},
 clear(){globalThis.PaperHolo&&globalThis.PaperHolo.clear();globalThis.PaperAnalysis?.clear("mx");S=null;chartData=equity=inspectData=null;prev={};sel={market:null,symbol:null,pinned:false};chartKey=equityKey=inspectKey='';
  for(const id of ['mx-tiles','mx-pos-body','mx-assets','mx-status','mx-blockers','mx-chart','mx-equity-svg','mx-brain-svg','mx-prices','mx-universe-form','mx-learning-form','mx-learning-summary','mx-learning-versions','mx-universe-counts','mx-brain-roles'])$(id).replaceChildren();
  for(const id of ['mx-action-result','mx-chart-note','mx-pos-note','mx-valuation-note','mx-errors','mx-equity-note','mx-brain-note'])$(id).textContent='';}
};
})();
// ---- 3D holographic brain ------------------------------------------------------------------------------------
// The silhouette, spin, rings and scan are VISUAL. Every bright point is REAL data handed in by PaperTerminal:
// a forecast saved in the journal, or a neuron of the loaded crypto network with its real activation.
// Without a browser canvas (tests, old browsers) every call is a no-op.
(()=>{
const ok=typeof requestAnimationFrame==='function'&&typeof document!=='undefined'&&typeof document.getElementById==='function';
const noop={feed(){},setVisible(){},clear(){}};
if(!ok){globalThis.PaperHolo=noop;return;}
let cv=null,ctx=null,raf=0,visible=false,onscreen=true,spin=true,yaw=.7,pitch=-.16,zoom=1,zoomTo=1,lastT=0,dpr=1,W=0,H=0,t0=0,
 shell=null,edges=null,mem=[],neurons=[],links=[],meta={},pal=null,palAt=0,hover=null,pinned=null,proj=[],pointers=new Map(),pinch=0,moved=false;
const reduce=globalThis.matchMedia?matchMedia('(prefers-reduced-motion: reduce)'):{matches:false};
const TAU=Math.PI*2;
function rng(seed){return()=>{seed|=0;seed=seed+0x6D2B79F5|0;let t=Math.imul(seed^seed>>>15,1|seed);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};}
function hash(s){let h=2166136261;for(const c of String(s))h=Math.imul(h^c.charCodeAt(0),16777619);return h>>>0;}

// Brain-shaped point cloud: two folded hemispheres with a fissure, temporal lobes, cerebellum and stem.
function buildShell(){
 const r=rng(20261120),pts=[];
 const sphere=()=>{const u=r()*2-1,a=r()*TAU,s=Math.sqrt(1-u*u);return[s*Math.cos(a),u,s*Math.sin(a)];};
 const fold=(x,y,z)=>1+.05*Math.sin(11*Math.atan2(y,z)+5*x)*Math.cos(9*Math.atan2(x,z+.001)-3*y)+.025*Math.sin(23*y+17*z);
 while(pts.length<2600){
  const side=r()<.5?-1:1;let[x,y,z]=sphere();
  const k=fold(x,y,z);x*=.47*k;y*=.6*k;z*=.92*k;
  if(y<-.22)y=-.22+(y+.22)*.45;
  const px=x+side*.3;if(px*side<.035)continue;
  pts.push({x:px,y:y+.08,z,kind:'cortex'});}
 for(let i=0;i<380;i++){const side=r()<.5?-1:1;let[x,y,z]=sphere();pts.push({x:side*.47+x*.24,y:-.24+y*.17,z:.08+z*.38,kind:'cortex'});}
 for(let i=0;i<520;i++){let[x,y,z]=sphere();if(z>.35)continue;const k=1+.09*Math.sin(46*y);pts.push({x:x*.5*k,y:-.43+y*.17,z:-.66+z*.27,kind:'cerebellum'});}
 for(let i=0;i<110;i++){const a=r()*TAU,h=r();pts.push({x:Math.cos(a)*.1,y:-.45-h*.5,z:-.3+Math.sin(a)*.1-h*.08,kind:'stem'});}
 shell=pts;
 const sub=pts.filter((_,i)=>i%4===0);edges=[];
 for(const a of sub){let best=null,bd=.018;for(const b of sub){if(a===b)continue;const d=(a.x-b.x)**2+(a.y-b.y)**2+(a.z-b.z)**2;if(d<bd){bd=d;best=b;}}if(best)edges.push([a,best]);}
}

function readPalette(){
 const s=getComputedStyle(cv),g=n=>s.getPropertyValue(n).trim();
 pal={gold:g('--holo')||'#e3b95b',crimson:g('--holo-2')||'#e04a5f',up:g('--holo-up')||'#4fd39d',down:g('--holo-down')||'#ff5f5f',text:g('--holo-text')||'#f4efe4',amber:g('--holo-warn')||'#ff9d47'};palAt=performance.now();
}
function rgba(hex,a){const h=hex.replace('#','');const n=parseInt(h.length===3?h.replace(/./g,c=>c+c):h,16);return`rgba(${n>>16&255},${n>>8&255},${n&255},${a})`;}

// ---- real data -> points ----
const pct=x=>x==null?'—':(Number(x)*100).toFixed(1)+' %';
const hm=v=>{if(!v)return'—';const d=new Date(v);return isNaN(d)?'—':d.toLocaleString('es-MX',{timeZone:'America/Mexico_City',hour12:false,day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});};
function outcomeOf(f){const o=f.outcome;if(!o)return'pending';if(o.status!=='resuelto')return'other';return(o.long_net||o.short_net)?'hit':'miss';}
function setMemories(list){
 const cortex=shell.filter(p=>p.kind==='cortex'),used=new Set();
 mem=list.map(f=>{let i=hash(f.id||(f.at+'|'+f.symbol+'|'+f.market))%cortex.length;while(used.has(i))i=(i+7)%cortex.length;used.add(i);
  const p=cortex[i],o=outcomeOf(f);return{x:p.x*1.04,y:p.y*1.04,z:p.z*1.04,kind:'memory',state:o,f};});
}
function setNetwork(net){
 neurons=[];links=[];if(!net||!net.architecture)return;
 const arch=net.architecture,acts=[net.inputs.map(i=>i.standardized)].concat(net.hidden,[[net.raw_probability]]);
 arch.forEach((n,l)=>{const zc=.62-l*(1.24/(arch.length-1)),rad=n===1?0:Math.min(.36,.1+n*.016),m=Math.max(...acts[l].map(Math.abs))||1;
  for(let i=0;i<n;i++){const a=i/n*TAU+l*.4;neurons.push({x:Math.cos(a)*rad,y:.12+Math.sin(a)*rad*.75,z:zc*.85,kind:'neuron',layer:l,index:i,act:acts[l][i],strength:Math.min(1,Math.abs(acts[l][i])/m),
   label:l===0?net.inputs[i].name:l===arch.length-1?'Salida':`Oculta ${l} · ${i+1}`,input:l===0?net.inputs[i]:null,net});}});
 const at=(l,i)=>neurons.find(n=>n.layer===l&&n.index===i);
 const all=[];net.weights.forEach((w,l)=>w.forEach((row,i)=>row.forEach((v,j)=>all.push([l,i,j,v]))));
 const maxw=Math.max(...all.map(a=>Math.abs(a[3])))||1;
 all.sort((a,b)=>Math.abs(b[3])-Math.abs(a[3])).slice(0,90).forEach(([l,i,j,v])=>links.push({a:at(l,i),b:at(l+1,j),w:v/maxw}));
}

// ---- projection ----
function project(p){
 const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
 const x1=p.x*cy+p.z*sy,z1=-p.x*sy+p.z*cy,y1=p.y*cp-z1*sp,z2=p.y*sp+z1*cp;
 const dist=3.1/zoom,depth=dist-z2;if(depth<.2)return null;
 const f=Math.min(W*.62,H)*1.18,s=f/depth;
 return{x:W/2+x1*s,y:H*.5-y1*s,s:s/(f/3.1),z:z2,depth};
}

function frame(t){
 raf=0;if(!visible||!onscreen||document.hidden)return;
 const dt=Math.min(64,t-(lastT||t));lastT=t;if(!t0)t0=t;
 if(spin&&!reduce.matches&&!pointers.size)yaw+=dt*.00011;
 zoom+=(zoomTo-zoom)*(reduce.matches?1:Math.min(1,dt*.012));
 if(!pal||t-palAt>1500)readPalette();
 draw(t);raf=requestAnimationFrame(frame);
}
function kick(){if(!raf&&visible)raf=requestAnimationFrame(frame);}

function draw(t){
 const c=ctx,time=(t-t0)/1000,still=reduce.matches;
 c.setTransform(dpr,0,0,dpr,0,0);c.clearRect(0,0,W,H);
 // floor rings + radar ticks (HUD)
 const base=project({x:0,y:-.98,z:0}),ring=Math.min(W,H)*.36*Math.min(1.6,zoom);
 if(base){c.save();c.translate(base.x,base.y);c.scale(1,.28);
  for(const[k,a]of[[1,.32],[.72,.22],[1.25,.12]]){c.beginPath();c.arc(0,0,ring*k,0,TAU);c.strokeStyle=rgba(pal.gold,a);c.lineWidth=1.2/(k*.8);c.stroke();}
  const rot=still?0:time*.5;for(let i=0;i<48;i++){const a=rot+i/48*TAU,r1=ring*1.25,r2=r1+(i%4?6:14);c.beginPath();c.moveTo(Math.cos(a)*r1,Math.sin(a)*r1);c.lineTo(Math.cos(a)*r2,Math.sin(a)*r2);c.strokeStyle=rgba(pal.gold,i%4?.18:.45);c.lineWidth=1.4;c.stroke();}
  c.beginPath();c.arc(0,0,ring*.72,rot*-1.6,rot*-1.6+1.2);c.strokeStyle=rgba(pal.crimson,.7);c.lineWidth=3;c.stroke();
  c.restore();}
 // scan plane sweeping through the brain
 const scanY=still?.1:Math.sin(time*.7)*.62-.1;
 // shell
 c.globalCompositeOperation='lighter';
 proj.length=0;
 c.lineWidth=.6;
 for(const[a,b]of edges){const pa=project(a),pb=project(b);if(!pa||!pb)continue;const al=.04+.16*Math.max(0,Math.min(1,(pa.z+1)/2));c.strokeStyle=rgba(pal.gold,al);c.beginPath();c.moveTo(pa.x,pa.y);c.lineTo(pb.x,pb.y);c.stroke();}
 for(const p of shell){const q=project(p);if(!q)continue;const front=Math.max(0,Math.min(1,(q.z+1.1)/2.2)),scan=Math.max(0,1-Math.abs(p.y-scanY)*14);
  const sz=Math.max(.8,Math.min(2.4,1.5*q.s*(p.kind==='stem'?.8:1))),fade=q.s>2.2?Math.max(.15,1-(q.s-2.2)*.45):1;c.fillStyle=rgba(scan>0?pal.text:pal.gold,(.1+.62*front+.5*scan)*fade);if(sz>1.6){c.beginPath();c.arc(q.x,q.y,sz/2,0,TAU);c.fill();}else c.fillRect(q.x-sz/2,q.y-sz/2,sz,sz);}
 // network links + neurons inside
 for(const L of links){const pa=project(L.a),pb=project(L.b);if(!pa||!pb)continue;c.strokeStyle=rgba(L.w>0?pal.up:pal.down,.08+.4*Math.abs(L.w));c.lineWidth=.5+1.4*Math.abs(L.w);c.beginPath();c.moveTo(pa.x,pa.y);c.lineTo(pb.x,pb.y);c.stroke();}
 for(const n of neurons){const q=project(n);if(!q)continue;const col=n.layer===0?(n.act>=0?pal.gold:pal.amber):n.layer===meta.layers-1?pal.text:pal.crimson,r=(1.6+3.2*n.strength)*q.s;
  glow(c,q.x,q.y,r,col,.25+.7*n.strength);proj.push({q,item:n,r});}
 // memories on the cortex
 for(const m of mem){const q=project(m);if(!q)continue;const col=m.state==='hit'?pal.up:m.state==='miss'?pal.down:m.state==='pending'?pal.gold:pal.amber;
  const pulse=m.state==='pending'&&!still?.75+.25*Math.sin(time*3+hash(m.f.id||m.f.at)%7):1,front=Math.max(.25,Math.min(1,(q.z+1.2)/2)),r=3.4*q.s*(.8+.4*front);
  glow(c,q.x,q.y,r,col,front*pulse);c.strokeStyle=rgba(col,.55*front);c.lineWidth=1;c.beginPath();c.arc(q.x,q.y,r*2.3,0,TAU);c.stroke();proj.push({q,item:m,r});}
 c.globalCompositeOperation='source-over';
 // labels when close enough
 if(zoom>1.45){const near=proj.filter(p=>p.item.kind==='memory'&&p.q.z>.05).sort((a,b)=>b.r-a.r).slice(0,Math.round(4+zoom*3));
  c.font='600 11px "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif';
  for(const p of near){if(p.q.y<70||p.q.y>H-50)continue;const f=p.item.f,txt=`${f.symbol} · ${hm(f.at)}`;c.fillStyle=rgba(pal.text,Math.min(1,(zoom-1.45)*2));c.fillText(txt,p.q.x+p.r+5,p.q.y+3);}}
 const sel=hover||pinned;if(sel){const q=project(sel);if(q){c.strokeStyle=pal.text;c.lineWidth=1.2;c.beginPath();c.arc(q.x,q.y,Math.max(7,4*q.s)+3,0,TAU);c.stroke();if(hover)tooltip(c,q,hover);}}
 hud(c);
}
function glow(c,x,y,r,col,a){r=Math.max(1.2,r);const g=c.createRadialGradient(x,y,0,x,y,r*3.2);g.addColorStop(0,rgba(col,Math.min(1,a)));g.addColorStop(.35,rgba(col,a*.45));g.addColorStop(1,rgba(col,0));c.fillStyle=g;c.beginPath();c.arc(x,y,r*3.2,0,TAU);c.fill();c.fillStyle=rgba('#ffffff',Math.min(.9,a*.8));c.beginPath();c.arc(x,y,r*.45,0,TAU);c.fill();}
function describe(it){
 if(it.kind==='memory'){const f=it.f,o=f.outcome;const res=it.state==='pending'?'pendiente de resultado':it.state==='other'?(o&&o.note||'sin resultado válido'):`${it.state==='hit'?'acertó':'no acertó'} (largo ${o.long_net?'sí':'no'} · corto ${o.short_net?'sí':'no'})`;
  return[`Pronóstico guardado · ${f.market==='spot'?'Spot':'Futuros'} · ${f.symbol}`,`Registrado ${hm(f.at)} · modelo ${f.model||'—'}`,`P(largo neto) ${pct(f.probabilities&&f.probabilities.long_net)} · P(corto neto) ${pct(f.probabilities&&f.probabilities.short_net)}`,`Resultado: ${res}`];}
 const n=it;if(n.input)return[`Entrada · ${n.input.name}`,`Valor ${Number(n.input.value).toPrecision(5)} · estandarizado ${Number(n.input.standardized).toFixed(3)}`];
 if(n.layer===meta.layers-1)return['Neurona de salida',`P bruta ${Number(n.net.raw_probability).toFixed(4)} · P calibrada ${pct(n.net.calibrated_probability)}`];
 return[`Neurona · ${n.label}`,`Activación real ${Number(n.act).toFixed(4)}`];
}
function tooltip(c,q,it){
 const lines=describe(it);c.font='12px "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif';
 const w=Math.max(...lines.map(l=>c.measureText(l).width))+20,h=lines.length*17+12;let x=q.x+14,y=q.y-h-10;if(x+w>W-8)x=q.x-w-14;if(y<8)y=q.y+14;
 c.fillStyle='rgba(8,8,8,.92)';c.strokeStyle=rgba(pal.gold,.6);c.lineWidth=1;c.beginPath();c.roundRect?c.roundRect(x,y,w,h,8):c.rect(x,y,w,h);c.fill();c.stroke();
 lines.forEach((l,i)=>{c.fillStyle=i?rgba(pal.text,.85):pal.gold;c.font=(i?'':'600 ')+'12px "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif';c.fillText(l,x+10,y+20+i*17);});
}
function hud(c){
 const g=pal.gold,m=16,L=22;c.strokeStyle=rgba(g,.55);c.lineWidth=1.5;
 for(const[x,y,dx,dy]of[[m,m,1,1],[W-m,m,-1,1],[m,H-m,1,-1],[W-m,H-m,-1,-1]]){c.beginPath();c.moveTo(x,y+dy*L);c.lineTo(x,y);c.lineTo(x+dx*L,y);c.stroke();}
 c.font='600 10px "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif';c.fillStyle=rgba(g,.9);
 const counts={hit:0,miss:0,pending:0,other:0};for(const x of mem)counts[x.state]++;
 c.fillText('CEREBRO CRIPTO · HOLOGRAMA',m+8,m+18);c.fillStyle=rgba(pal.text,.75);
 c.fillText(`MEMORIAS ${mem.length} · NEURONAS ${neurons.length}`,m+8,m+33);
 if(meta.version)c.fillText(`MODELO ${String(meta.version).slice(-22)}`,m+8,m+48);
 const right=[`ZOOM ${zoom.toFixed(1)}×`,`ACERTÓ ${counts.hit} · FALLÓ ${counts.miss} · PENDIENTE ${counts.pending}`];
 if(W<560){right.forEach((s,i)=>c.fillText(s,m+8,m+(meta.version?63:48)+i*15));}else{c.textAlign='right';right.forEach((s,i)=>c.fillText(s,W-m-8,m+18+i*15));c.textAlign='left';}
 if(!mem.length&&!neurons.length){c.textAlign='center';c.fillStyle=rgba(pal.text,.8);c.font='13px "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif';c.fillText('Aún no hay memorias ni red cargada: solo se muestra la silueta.',W/2,H-28);c.textAlign='left';}
}

// ---- interaction ----
function pick(x,y){let best=null,bd=1e9;for(const p of proj){const d=Math.hypot(p.q.x-x,p.q.y-y);if(d<Math.max(10,p.r*3)&&d<bd){bd=d;best=p.item;}}return best;}
function showDetail(it){const out=$('mx-holo-detail');out.textContent=it?describe(it).join(' · '):'Toca o haz clic en un punto para ver qué guardó.';}
function resize(){const r=cv.getBoundingClientRect();dpr=Math.min(2,globalThis.devicePixelRatio||1);W=Math.max(1,r.width);H=Math.max(1,r.height);cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr);kick();}
function setZoom(z){zoomTo=Math.max(.85,Math.min(2.8,z));kick();}
function init(){
 cv=$('mx-holo');if(!cv||!cv.getContext)return false;ctx=cv.getContext('2d');if(!ctx)return false;
 buildShell();readPalette();spin=!reduce.matches;$('mx-holo-rotate').textContent=spin?'Pausar giro':'Girar';
 if(globalThis.ResizeObserver)new ResizeObserver(resize).observe(cv);else addEventListener('resize',resize);
 if(globalThis.IntersectionObserver)new IntersectionObserver(e=>{onscreen=e[0].isIntersecting;kick();}).observe(cv);
 document.addEventListener('visibilitychange',kick);
 const local=e=>{const r=cv.getBoundingClientRect();return[e.clientX-r.left,e.clientY-r.top];};
 cv.addEventListener('pointerdown',e=>{cv.setPointerCapture(e.pointerId);pointers.set(e.pointerId,local(e));moved=false;if(pointers.size===2){const[a,b]=[...pointers.values()];pinch=Math.hypot(a[0]-b[0],a[1]-b[1]);}cv.classList.add('dragging');});
 cv.addEventListener('pointermove',e=>{const p=local(e);
  if(pointers.has(e.pointerId)){const prev=pointers.get(e.pointerId);pointers.set(e.pointerId,p);
   if(pointers.size===2){const[a,b]=[...pointers.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(pinch)setZoom(zoomTo*d/pinch);pinch=d;moved=true;}
   else{const dx=p[0]-prev[0],dy=p[1]-prev[1];if(Math.abs(dx)+Math.abs(dy)>1)moved=true;yaw+=dx*.008;pitch=Math.max(-1.1,Math.min(1.1,pitch+dy*.006));}
   kick();return;}
  const h=pick(p[0],p[1]);if(h!==hover){hover=h;cv.style.cursor=h?'pointer':'';kick();}});
 const up=e=>{pointers.delete(e.pointerId);if(pointers.size<2)pinch=0;if(!pointers.size)cv.classList.remove('dragging');};
 cv.addEventListener('pointerup',e=>{if(!moved){const p=local(e);pinned=pick(p[0],p[1]);showDetail(pinned);}up(e);});
 cv.addEventListener('pointercancel',up);cv.addEventListener('pointerleave',()=>{if(hover){hover=null;kick();}});
 cv.addEventListener('wheel',e=>{e.preventDefault();setZoom(zoomTo*Math.exp(-e.deltaY*.0016));},{passive:false});
 cv.addEventListener('keydown',e=>{const k=e.key;
  if(k==='ArrowLeft')yaw-=.12;else if(k==='ArrowRight')yaw+=.12;else if(k==='ArrowUp')pitch=Math.max(-1.1,pitch-.1);else if(k==='ArrowDown')pitch=Math.min(1.1,pitch+.1);
  else if(k==='+'||k==='=')setZoom(zoomTo*1.2);else if(k==='-')setZoom(zoomTo/1.2);else return;e.preventDefault();kick();});
 $('mx-holo-in').addEventListener('click',()=>setZoom(zoomTo*1.3));
 $('mx-holo-out').addEventListener('click',()=>setZoom(zoomTo/1.3));
 $('mx-holo-reset').addEventListener('click',()=>{yaw=.7;pitch=-.16;setZoom(1);pinned=null;showDetail(null);});
 $('mx-holo-rotate').addEventListener('click',e=>{spin=!spin;e.currentTarget.textContent=spin?'Pausar giro':'Girar';e.currentTarget.setAttribute('aria-pressed',String(!spin));kick();});
 showDetail(null);resize();return true;
}
let ready=null;
globalThis.PaperHolo={
 feed(d){if(ready===null)ready=init();if(!ready)return;
  setMemories(d.forecasts||[]);setNetwork(d.net);meta={version:d.model&&d.model.version,layers:d.net&&d.net.architecture?d.net.architecture.length:0};
  if(pinned&&!mem.includes(pinned)&&!neurons.includes(pinned)){pinned=null;showDetail(null);}hover=null;kick();},
 setVisible(v){visible=!!v;if(visible){if(ready===null)ready=init();lastT=0;kick();}},
 clear(){mem=[];neurons=[];links=[];meta={};pinned=hover=null;if(ready)showDetail(null);}
};
})();

// «Análisis del bot»: right-hand panel of the large per-asset charts (MEXC simulation and OKX DEMO).
// Shows which indicators the strategy really uses («Usado por la estrategia»), which were evaluated without proven
// improvement («Candidato en evaluación»: RSI, ADX, ATR, volumen relativo) and which are only a reading aid («Solo visual»).
// Pure presentation. It receives exactly the candles that the «Mercado» panel already drew (same server response,
// same refresh cycle; no request of its own) and computes indicators from those candles only. It never decides,
// never trades and never writes anything except the viewer's show/hide preferences (localStorage, optional).
(()=>{
const NS='http://www.w3.org/2000/svg';
// Parameters actually used by the rule policy mexc-rules-v1 / okx-rules-v1 (mexc/policy.py): EMA_FAST, EMA_SLOW,
// WARMUP and the 100-bar window (closes[-EMA_SLOW*2:]) seeded with its first close.
const RULES={fast:20,slow:50,warmup:60,window:100,barMs:60000};
const BB={n:20,k:2},RSI_N=14,ATR_N=14,ADX_N=14,RVOL_N=20;
// mexc/policy.py constants (okx/service.py imports the same module as `rules`)
const POLICY_RULES={retBars:15,rangeBars:30,maxRange:0.03,maxSpreadBps:5,cooldownMin:15,minHoldRev:5};
const INSUFFICIENT='Datos insuficientes';

// ---- calculations (exported for tests) ----------------------------------------------------------------------
// Standard EMA: seeded with the simple mean of the first n values; null until n values exist.
function ema(values,n){const out=new Array(values.length).fill(null);if(values.length<n)return out;
 let e=0;for(let i=0;i<n;i++)e+=values[i];e/=n;out[n-1]=e;const k=2/(n+1);
 for(let i=n;i<values.length;i++){e=values[i]*k+e*(1-k);out[i]=e;}return out;}
// The bot's own EMA on 1-minute bars (mexc/policy.py features()): most recent run of consecutive bars, at least WARMUP of
// them, last WINDOW closes seeded with the first one. A value is produced only when it can be reproduced exactly from the
// bars available here (a run that may continue before the first bar received cannot be reproduced and stays null).
function botEma(closes,times,n){const out=new Array(closes.length).fill(null),k=2/(n+1);let start=0;
 for(let i=0;i<closes.length;i++){
  if(i>0&&times[i]-times[i-1]!==RULES.barMs)start=i;
  const len=i-start+1,ws=Math.max(start,i-RULES.window+1);
  const known=start>0||i-RULES.window+1>=0;              // the bot's window lies entirely inside the data received
  if(!known||len<RULES.warmup)continue;
  let e=closes[ws];for(let j=ws+1;j<=i;j++)e=closes[j]*k+e*(1-k);out[i]=e;}
 return out;}
// Bollinger: simple mean of n closes ± k population standard deviations.
function bollinger(values,n,k){const mid=new Array(values.length).fill(null),up=mid.slice(),dn=mid.slice();
 for(let i=n-1;i<values.length;i++){let s=0;for(let j=i-n+1;j<=i;j++)s+=values[j];const m=s/n;let q=0;for(let j=i-n+1;j<=i;j++)q+=(values[j]-m)**2;
  const sd=Math.sqrt(q/n);mid[i]=m;up[i]=m+k*sd;dn[i]=m-k*sd;}
 return {mid,up,dn};}
// RSI with Wilder smoothing; needs n+1 closes.
function rsi(values,n){const out=new Array(values.length).fill(null);if(values.length<n+1)return out;
 let g=0,l=0;for(let i=1;i<=n;i++){const d=values[i]-values[i-1];if(d>0)g+=d;else l-=d;}g/=n;l/=n;
 const val=()=>l===0?(g===0?50:100):100-100/(1+g/l);out[n]=val();
 for(let i=n+1;i<values.length;i++){const d=values[i]-values[i-1];g=(g*(n-1)+Math.max(d,0))/n;l=(l*(n-1)+Math.max(-d,0))/n;out[i]=val();}
 return out;}
// ATR (Wilder): first value = mean of the first n true ranges (index n), then (ATR*(n-1)+TR)/n.
function atr(h,l,c,n){const m=c.length,out=new Array(m).fill(null);if(m<=n)return out;
 const tr=i=>Math.max(h[i]-l[i],Math.abs(h[i]-c[i-1]),Math.abs(l[i]-c[i-1]));
 let v=0;for(let i=1;i<=n;i++)v+=tr(i);v/=n;out[n]=v;for(let i=n+1;i<m;i++){v=(v*(n-1)+tr(i))/n;out[i]=v;}return out;}
// ADX (Wilder): Wilder sums of TR, +DM, -DM -> +DI/-DI -> DX; ADX = mean of the first n DX (index 2n-1), then Wilder smoothing.
function adx(h,l,c,n){const m=c.length,a=new Array(m).fill(null),p=a.slice(),q=a.slice();if(m<=n)return {adx:a,pdi:p,mdi:q};
 const tr=[0],pdm=[0],mdm=[0];
 for(let i=1;i<m;i++){const up=h[i]-h[i-1],dn=l[i-1]-l[i];pdm.push(up>dn&&up>0?up:0);mdm.push(dn>up&&dn>0?dn:0);tr.push(Math.max(h[i]-l[i],Math.abs(h[i]-c[i-1]),Math.abs(l[i]-c[i-1])));}
 let st=0,sp=0,sm=0;for(let i=1;i<=n;i++){st+=tr[i];sp+=pdm[i];sm+=mdm[i];}
 const dx=new Array(m).fill(null);
 for(let i=n;i<m;i++){if(i>n){st=st-st/n+tr[i];sp=sp-sp/n+pdm[i];sm=sm-sm/n+mdm[i];}if(st===0)continue;
  const pi=100*sp/st,mi=100*sm/st;p[i]=pi;q[i]=mi;dx[i]=pi+mi===0?0:100*Math.abs(pi-mi)/(pi+mi);}
 const first=2*n-1;if(m<=first)return {adx:a,pdi:p,mdi:q};for(let j=n;j<=first;j++)if(dx[j]==null)return {adx:a,pdi:p,mdi:q};
 let v=0;for(let j=n;j<=first;j++)v+=dx[j];v/=n;a[first]=v;for(let i=first+1;i<m;i++){if(dx[i]==null)break;v=(v*(n-1)+dx[i])/n;a[i]=v;}
 return {adx:a,pdi:p,mdi:q};}
// Relative volume: volume / mean of the previous n volumes.
function rvol(v,n){const m=v.length,out=new Array(m).fill(null);for(let i=n;i<m;i++){let s=0;for(let j=i-n;j<i;j++)s+=v[j];const b=s/n;out[i]=b>0?v[i]/b:null;}return out;}
// Gaps: every series is computed per run of consecutive candles (step = candle length); a hole restarts the warm-up.
function runsOf(times,step){const out=[];let a=0;for(let i=1;i<times.length;i++)if(times[i]-times[i-1]!==step){out.push([a,i]);a=i;}if(times.length)out.push([a,times.length]);return out;}
function perRun(times,step,fn,...cols){const out=new Array(times.length).fill(null);
 for(const[a,b]of runsOf(times,step)){const part=fn(...cols.map(col=>col.slice(a,b)));for(let i=0;i<part.length;i++)out[a+i]=part[i];}return out;}
// Everything for one chart. Only closed candles feed the indicators; a candle still forming gets no value.
function compute(candles,{oneMinute,forming,bot,stepMs}){
 const closedN=forming>=0?forming:candles.length,cl=candles.slice(0,closedN),closes=cl.map(c=>c.c),times=cl.map(c=>c.t);
 const highs=cl.map(c=>c.h),lows=cl.map(c=>c.l),vols=cl.map(c=>c.v==null?NaN:Number(c.v));
 const step=stepMs||(oneMinute?RULES.barMs:(times.length>1?times[1]-times[0]:RULES.barMs));
 const pad=a=>a.concat(new Array(candles.length-a.length).fill(null));
 let e20,e50,exact,server=false;
 if(Array.isArray(bot)&&bot.length===candles.length){      // the server's own policy values (mexc/chart.py bot_ema), one per candle
  e20=bot.slice(0,closedN).map(p=>p&&p[0]!=null?Number(p[0]):null);e50=bot.slice(0,closedN).map(p=>p&&p[1]!=null?Number(p[1]):null);exact=true;server=true;}
 else if(oneMinute){e20=botEma(closes,times,RULES.fast);e50=botEma(closes,times,RULES.slow);exact=true;}
 else{e20=perRun(times,step,x=>ema(x,RULES.fast),closes);e50=perRun(times,step,x=>ema(x,RULES.slow),closes);exact=false;}
 const bm=perRun(times,step,x=>bollinger(x,BB.n,BB.k).mid,closes),bu=perRun(times,step,x=>bollinger(x,BB.n,BB.k).up,closes),bd=perRun(times,step,x=>bollinger(x,BB.n,BB.k).dn,closes);
 const ax=perRun(times,step,(H,L,C)=>adx(H,L,C,ADX_N).adx,highs,lows,closes),pd=perRun(times,step,(H,L,C)=>adx(H,L,C,ADX_N).pdi,highs,lows,closes),md=perRun(times,step,(H,L,C)=>adx(H,L,C,ADX_N).mdi,highs,lows,closes);
 const at=perRun(times,step,(H,L,C)=>atr(H,L,C,ATR_N),highs,lows,closes);
 const rv=vols.some(x=>isNaN(x))?new Array(closedN).fill(null):perRun(times,step,V=>rvol(V,RVOL_N),vols);
 return {ema20:pad(e20),ema50:pad(e50),bbMid:pad(bm),bbUp:pad(bu),bbDn:pad(bd),rsi:pad(perRun(times,step,x=>rsi(x,RSI_N),closes)),
  atr:pad(at),atrPct:pad(at.map((v,i)=>v==null?null:v/closes[i]*100)),adx:pad(ax),pdi:pad(pd),mdi:pad(md),rvol:pad(rv),
  exact,server,closedN,step,gaps:runsOf(times,step).length-1};}

// ---- helpers --------------------------------------------------------------------------------------------------
function sv(tag,attrs,...kids){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs||{})){if(k==='text')n.textContent=v;else if(v!=null)n.setAttribute(k,String(v));}for(const k of kids)if(k!=null)n.append(k);return n;}
function el(tag,attrs,...kids){const n=document.createElement(tag);for(const[k,v]of Object.entries(attrs||{})){if(k==='text')n.textContent=v;else if(k.startsWith('on'))n.addEventListener(k.slice(2),v);else if(v!==false&&v!=null)n.setAttribute(k,v===true?'':v);}for(const k of kids)if(k!=null)n.append(k);return n;}
// Strategy indicators start visible; candidates and visual-only aids start hidden (the viewer can turn them on).
const DEFAULTS={ema20:true,ema50:true,bb:false,rsi:false,adx:false,atr:false,rvol:false};
function prefs(key){try{const v=JSON.parse(localStorage.getItem('paper-analysis-v2-'+key)||'null');if(v&&typeof v==='object')return Object.assign({},DEFAULTS,v);}catch(e){}return Object.assign({},DEFAULTS);}
function savePrefs(key,p){try{localStorage.setItem('paper-analysis-v2-'+key,JSON.stringify(p));}catch(e){}}
// Polyline through the non-null points; a null breaks the line (no value is invented across a gap).
function path(xs,vals,Y){let d='',pen=false;for(let i=0;i<vals.length;i++){const v=vals[i];if(v==null||!isFinite(v)){pen=false;continue;}d+=(pen?'L':'M')+xs[i].toFixed(1)+','+Y(v).toFixed(1);pen=true;}return d;}
function lastValue(vals,upTo){for(let i=upTo-1;i>=0;i--)if(vals[i]!=null)return {v:vals[i],i};return null;}
function valAt(vals,n){return vals&&n>0&&vals[n-1]!=null?vals[n-1]:null;}
// Stale data: the last closed candle ended long ago (observation stopped). Threshold: 2 candles, at least 10 min.
function staleText(st){const o=st.opts,c=st.calc;if(!c||!c.closedN)return '';const k=o.candles[c.closedN-1],step=(o.candleMinutes||1)*60000,end=k.t+step,age=Date.now()-end;
 if(age<=Math.max(10*60000,2*step))return '';const h=age/3600000,txt=h>=48?`${Math.round(h/24)} días`:h>=1?`${h.toFixed(1).replace('.',',')} h`:`${Math.round(age/60000)} min`;
 return `Datos antiguos: la última vela cerrada terminó hace ${txt} (${o.timeLabel(end)}). Este mercado no está recibiendo velas nuevas; los valores describen ese momento, no el mercado actual.`;}
const pctTxt=(v,d=2)=>v==null?'—':(v*100).toFixed(d)+' %';
const n1=v=>v==null?'—':v.toFixed(1),n2=v=>v==null?'—':v.toFixed(2);

// Result of the isolated evaluation (backtests/indicadores_v1, protocol registered 27/11/2026; MEXC futures, 13 symbols,
// test 16/11–27/11, costs: 0.05 % fee + 2 bp spread/slippage per side). None improved the reference: all stay in observation.
const EVAL={date:'27/11/2026',ref:{n:7279,bps:-15.1},report:'entregas-paper-v1/evaluacion-indicadores-20261127',
 rsi:{rule:'largos con RSI 50–80, cortos 20–50',n:7266,bps:-15.1},adx:{rule:'ADX ≥ 25',n:4081,bps:-15.2},
 atr:{rule:'stop = 2 × ATR, objetivo = 2 × stop',n:8029,bps:-14.7},rvol:{rule:'volumen relativo ≥ 1,0',n:6093,bps:-15.0}};
const evalText=id=>{const e=EVAL[id];return `Evaluado el ${EVAL.date} como filtro «${e.rule}»: ${e.n} operaciones, ${e.bps.toFixed(1)} pb por operación frente a ${EVAL.ref.bps.toFixed(1)} pb de la estrategia actual (${EVAL.ref.n}); sin mejora demostrada. En observación: no participa en las decisiones.`;};
const CAT={strategy:'Usado por la estrategia',candidate:'Candidato en evaluación',visual:'Solo visual'};
const INDICATORS=[
 {id:'ema20',label:'EMA 20',params:'20 cierres de 1 min · ventana 100 · calentamiento 60',cat:'strategy',color:'var(--an-ema20)',overlay:true},
 {id:'ema50',label:'EMA 50',params:'50 cierres de 1 min · ventana 100 · calentamiento 60',cat:'strategy',color:'var(--an-ema50)',overlay:true},
 {id:'rsi',label:'RSI',params:'14 · Wilder',cat:'candidate',color:'var(--an-rsi)'},
 {id:'adx',label:'ADX · +DI · −DI',params:'14 · Wilder',cat:'candidate',color:'var(--an-adx)'},
 {id:'atr',label:'ATR',params:'14 · Wilder · en % del precio',cat:'candidate',color:'var(--an-atr)'},
 {id:'rvol',label:'Volumen relativo',params:'vela / media de las 20 anteriores',cat:'candidate',color:'var(--an-rvol)'},
 {id:'bb',label:'Bollinger',params:'20 · 2σ',cat:'visual',color:'var(--an-bb)',overlay:true}];

const charts={};
// opts: {svg,left,legend,hover,note,sub,rules,geom:{W,L,R,T,PH},lo,hi,fmt,axisFmt,candles:[{t,o,h,l,c,v,x}],bw,forming,oneMinute,candleMinutes,
//        botEma,policy:{id,decides,text},strategy:{...},levels,markers,last,xTicks,timeLabel,empty,symbol}
function render(key,opts){
 const st=charts[key]||(charts[key]={prefs:prefs(key)});st.opts=opts;
 const {svg}=opts;if(!svg)return;
 const cs=opts.candles||[];
 st.calc=cs.length?compute(cs,{oneMinute:!!opts.oneMinute,forming:opts.forming==null?-1:opts.forming,bot:opts.botEma,stepMs:(opts.candleMinutes||1)*60000}):null;
 draw(key);bindHover(key);
}
// ---- strategy rules evaluated on the last closed candle (only from data already on screen) ------------------------
function ruleRows(st){
 const o=st.opts,c=st.calc,S=o.strategy||{},P=S.params||{},fmt=o.fmt,cs=o.candles||[],n=c?c.closedN:0,last=n?cs[n-1]:null;
 const e20=c&&valAt(c.ema20,n),e50=c&&valAt(c.ema50,n),close=last&&last.c;
 let trend='—',trendOk=null;
 if(close!=null&&e20!=null&&e50!=null){const up=close>e20&&e20>e50,dn=close<e20&&e20<e50;
  trend=`cierre ${fmt(close)} · EMA 20 ${fmt(e20)} · EMA 50 ${fmt(e50)} → ${up?'alcista':dn?'bajista':'sin tendencia ordenada'}`;trendOk=up||(dn&&P.allowShort);}
 else if(c)trend=INSUFFICIENT;
 // return 15 m and 30 m range: exactly as the policy (consecutive 1-minute bars); not measurable on aggregated candles
 let ret='—',retOk=null,rng='—',rngOk=null;
 if(c&&o.oneMinute&&n){let rs=n-1;while(rs>0&&cs[rs].t-cs[rs-1].t===60000)rs--;const len=n-rs;
  if(len>P.retBars){const r=cs[n-1].c/cs[n-1-P.retBars].c-1;ret=pctTxt(r,3);retOk=!P.allowShort?r>0:trend.includes('alcista')?r>0:trend.includes('bajista')?r<0:null;/* spot: only longs, so only r > 0 counts */}else ret=INSUFFICIENT;
  if(len>=P.rangeBars){let h=-Infinity,l=Infinity;for(let i=n-P.rangeBars;i<n;i++){h=Math.max(h,cs[i].h);l=Math.min(l,cs[i].l);}const r=(h-l)/cs[n-1].c;rng=pctTxt(r,2);rngOk=r<=P.maxRange;}else rng=INSUFFICIENT;}
 else if(c){ret=rng=`se mide en velas de 1 min (vista ${o.market==='okx'?'actual':'1 h'})`;}
 const spread=S.spreadBps==null?'sin cotización vigente':`${S.spreadBps.toFixed(2)} pb`,spreadOk=S.spreadBps==null?null:S.spreadBps<=P.maxSpreadBps;
 return [
  ['Tendencia','cierre > EMA 20 > EMA 50 (largo)'+(P.allowShort?'; inverso (corto)':'; solo largos'),trend,trendOk],
  ['Impulso',`retorno de ${P.retBars} min ${P.allowShort?'> 0 largo / < 0 corto':'> 0'}`,ret,retOk],
  ['Mercado errático',`rango de ${P.rangeBars} min ≤ ${pctTxt(P.maxRange,0)}`,rng,rngOk],
  ['Spread',`≤ ${P.maxSpreadBps} pb`,spread,spreadOk],
  ['Enfriamiento',`${P.cooldownMin} min tras una salida del mismo activo`,'lo aplica el servidor',null],
  ...(S.extraEntry||[]).map(x=>[x[0],x[1],x[2]||'lo aplica el servidor',x[3]==null?null:x[3]]),
  ['Salidas',`stop ${pctTxt(P.stopPct,1)} · objetivo ${pctTxt(P.takePct,1)} · tiempo ${P.maxHold} min · reversión (cierre < EMA 20 y retorno 5 min < 0, tras ${P.minHoldRev} min)`,S.trigger||'',null]];
}
function renderRules(key){
 const st=charts[key],o=st.opts,S=o.strategy;if(!o.rules)return;
 if(!S||!st.calc){o.rules.replaceChildren();return;}
 const rows=ruleRows(st),badge=v=>v==null?el('span',{class:'an-st na',text:'—'}):el('span',{class:'an-st '+(v?'ok':'no'),text:v?'cumple':'no cumple'});
 const d=S.decision;
 o.rules.replaceChildren(
  el('div',{class:'an-rules-head'},el('strong',{text:`Reglas de la estrategia · ${S.market}`}),el('span',{class:'an-tag strategy',text:CAT.strategy}),
   el('small',{text:`${S.policyId}${o.policy&&!o.policy.decides?' (no decide ahora: '+o.policy.text+')':' · decide ahora'} · valores en la última vela cerrada${st.calc.closedN?' ('+o.timeLabel(o.candles[st.calc.closedN-1].t)+')':''}`})),
  el('div',{class:'an-rules'},...rows.map(r=>el('div',{class:'an-rule'},el('div',{class:'an-rule-h'},el('strong',{text:r[0]}),badge(r[3])),
   el('small',{class:'an-rp',text:r[1]}),r[2]?el('span',{class:'an-rv',text:r[2]}):null))),
  staleText(st)?el('p',{class:'an-stale',role:'status',text:staleText(st)}):null,
  el('p',{class:'an-decision'},el('strong',{text:'Última evaluación real del bot: '}),
   d?`${d.text}${d.reasons&&d.reasons.length?' — '+d.reasons.join(' · '):''}${d.at?' · '+o.timeLabel(d.at):''}`:'sin evaluación registrada para este activo en esta sesión.'),
  el('p',{class:'fine an-disclaimer',text:'«Cumple / no cumple» es una lectura de las velas mostradas, no una orden ni una probabilidad de éxito: la decisión real la toma el servidor con cotizaciones vigentes y aparece arriba como última evaluación.'}));
}
// ---- drawing ----------------------------------------------------------------------------------------------------
function draw(key){
 const st=charts[key],o=st.opts,p=st.prefs,svg=o.svg,cs=o.candles||[],c=st.calc;
 const subs=['rsi','adx','atr','rvol'].filter(k=>p[k]),GAP=14,SH=74,B=24;
 const {W,L,R,T,PH}=o.geom,H=T+PH+subs.length*(GAP+SH)+B;
 svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.replaceChildren();
 renderLegend(key);renderRules(key);
 if(!c||cs.length<2){svg.append(sv('text',{x:20,y:60,fill:'currentColor','font-size':13,text:o.empty||`${INSUFFICIENT}: hacen falta velas guardadas de este activo para calcular indicadores.`}));
  if(o.hover)o.hover.textContent='';svg.setAttribute('aria-label','Análisis del bot sin velas suficientes');return;}
 const lo=o.lo,hi=o.hi,Y=v=>T+(hi-v)/(hi-lo)*PH,xs=cs.map(k=>k.x),fmt=o.fmt,clip='an-clip-'+key;
 svg.append(sv('defs',{},sv('clipPath',{id:clip},sv('rect',{x:L,y:T,width:W-L-R,height:PH}))));
 for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4,y=Y(v);svg.append(sv('line',{x1:L,x2:W-R,y1:y,y2:y,stroke:'currentColor',opacity:.12}),sv('text',{x:W-R+4,y:y+3,fill:'currentColor','font-size':10,opacity:.8,text:(o.axisFmt||fmt)(v)}));}
 const g=sv('g',{'clip-path':`url(#${clip})`});svg.append(g);
 if(p.bb){const pts=[];for(let i=0;i<cs.length;i++)if(c.bbUp[i]!=null)pts.push(i);
  if(pts.length>1)g.append(sv('path',{d:'M'+pts.map(i=>xs[i].toFixed(1)+','+Y(c.bbUp[i]).toFixed(1)).join('L')+'L'+pts.slice().reverse().map(i=>xs[i].toFixed(1)+','+Y(c.bbDn[i]).toFixed(1)).join('L')+'Z',fill:'var(--an-bb)',opacity:.08}));
  for(const a of [c.bbUp,c.bbDn])g.append(sv('path',{d:path(xs,a,Y),fill:'none',stroke:'var(--an-bb)','stroke-width':1,'stroke-dasharray':'1 3','stroke-linecap':'round'}));
  g.append(sv('path',{d:path(xs,c.bbMid,Y),fill:'none',stroke:'var(--an-bb)','stroke-width':1,opacity:.6}));}
 const bw=o.bw;
 cs.forEach((k,i)=>{const upc=k.c>=k.o,col=upc?'var(--up)':'var(--down)',forming=i===o.forming;
  g.append(sv('line',{x1:k.x,x2:k.x,y1:Y(k.h),y2:Y(k.l),stroke:col,'stroke-width':1,opacity:forming?.7:1}),
   sv('rect',{x:k.x-bw/2,y:Math.min(Y(k.o),Y(k.c)),width:bw,height:Math.max(1,Math.abs(Y(k.o)-Y(k.c))),fill:forming?'none':col,stroke:forming?col:'none','stroke-dasharray':forming?'2 2':null}));});
 if(p.ema50)g.append(sv('path',{d:path(xs,c.ema50,Y),fill:'none',stroke:'var(--an-ema50)','stroke-width':1.8,'stroke-linejoin':'round'}));
 if(p.ema20)g.append(sv('path',{d:path(xs,c.ema20,Y),fill:'none',stroke:'var(--an-ema20)','stroke-width':1.8,'stroke-linejoin':'round'}));
 for(const lv of o.levels||[]){if(lv.value==null||lv.value<lo||lv.value>hi)continue;const y=Y(lv.value);
  svg.append(sv('line',{x1:L,x2:W-R,y1:y,y2:y,stroke:lv.color,'stroke-dasharray':lv.dash||'6 4','stroke-width':1.2}),
   sv('text',{x:W-R-4,y:y-3,'text-anchor':'end',fill:lv.color,'font-size':10,text:`${lv.name} ${fmt(lv.value)}`}));}
 if(o.last!=null&&o.last>=lo&&o.last<=hi){const y=Y(o.last);svg.append(sv('line',{x1:L,x2:W-R,y1:y,y2:y,stroke:'currentColor','stroke-width':1,opacity:.45}),
  sv('rect',{x:W-R,y:y-8,width:R-2,height:16,fill:'var(--panel)',stroke:'currentColor',opacity:.9}),sv('text',{x:W-R+4,y:y+4,fill:'currentColor','font-size':10,text:fmt(o.last)}));}
 for(const m of o.markers||[]){if(m.price<lo||m.price>hi)continue;const y=Y(m.price);
  svg.append(sv('path',{d:m.up?`M${m.x},${y-9} l7,13 h-14 z`:`M${m.x},${y+9} l7,-13 h-14 z`,fill:m.color,stroke:'var(--bg)','stroke-width':1.2},sv('title',{text:m.title})));}
 if(o.forming>=0){const k=cs[o.forming];svg.append(sv('text',{x:Math.min(k.x+4,W-R-4),y:T+11,'text-anchor':'end',fill:'currentColor','font-size':10,opacity:.85,text:'vela en formación'}));}
 // oscillators: one sub-panel each, own scale, own label with its category
 let top=T+PH;
 const panel=(label,color,lo2,hi2,refs,fmtAxis)=>{top+=GAP;const y0=top,SY=v=>y0+(hi2-v)/(hi2-lo2)*SH;
  svg.append(sv('rect',{x:L,y:y0,width:W-L-R,height:SH,fill:'currentColor',opacity:.03}));
  for(const r of refs){if(r.v<lo2||r.v>hi2)continue;svg.append(sv('line',{x1:L,x2:W-R,y1:SY(r.v),y2:SY(r.v),stroke:r.color||'currentColor','stroke-dasharray':r.dash||'3 3',opacity:r.op||.35}));
   if(r.label)svg.append(sv('text',{x:W-R+4,y:SY(r.v)+3,fill:r.color||'currentColor','font-size':9,opacity:.85,text:r.label}));}
  svg.append(sv('text',{x:W-R+4,y:y0+8,fill:'currentColor','font-size':9,opacity:.7,text:fmtAxis(hi2)}),
   sv('text',{x:L+4,y:y0+11,fill:color,'font-size':10,text:label}));
  top+=SH;return SY;};
 const empty=(SY,msg)=>svg.append(sv('text',{x:(L+W-R)/2,y:top-SH/2+4,'text-anchor':'middle',fill:'currentColor','font-size':11,opacity:.8,text:msg}));
 const cand=' · candidato en evaluación';
 for(const k of subs){
  if(k==='rsi'){const SY=panel('RSI 14'+cand,'var(--an-rsi)',0,100,[{v:70,label:'70'},{v:50,op:.15,dash:'0'},{v:30,label:'30'}],v=>'');
   const d=path(xs,c.rsi,SY);if(d)svg.append(sv('path',{d,fill:'none',stroke:'var(--an-rsi)','stroke-width':1.5}));else empty(SY,`${INSUFFICIENT} (RSI 14: ${RSI_N+1} velas consecutivas)`);}
  if(k==='adx'){const SY=panel('ADX 14 · +DI · −DI'+cand,'var(--an-adx)',0,100,[{v:25,label:'25'},{v:20,label:'20',op:.2}],v=>'');
   const d=path(xs,c.adx,SY);
   svg.append(sv('path',{d:path(xs,c.pdi,SY),fill:'none',stroke:'var(--up)','stroke-width':1,opacity:.65}),sv('path',{d:path(xs,c.mdi,SY),fill:'none',stroke:'var(--down)','stroke-width':1,opacity:.65}));
   if(d)svg.append(sv('path',{d,fill:'none',stroke:'var(--an-adx)','stroke-width':1.8}));else empty(SY,`${INSUFFICIENT} (ADX 14: ${2*ADX_N} velas consecutivas)`);}
  if(k==='atr'){const vals=c.atrPct.filter(v=>v!=null),cost=o.strategy&&o.strategy.costRT!=null?o.strategy.costRT*100:null;
   const hi2=Math.max(...vals,cost||0,1e-6)*1.15;
   const SY=panel('ATR 14 en % del precio'+cand,'var(--an-atr)',0,hi2,cost!=null?[{v:cost,color:'var(--amber)',dash:'5 3',op:.9,label:'costo'}]:[],v=>v.toFixed(2)+'%');
   const d=path(xs,c.atrPct,SY);if(d)svg.append(sv('path',{d,fill:'none',stroke:'var(--an-atr)','stroke-width':1.5}));else empty(SY,`${INSUFFICIENT} (ATR 14: ${ATR_N+1} velas consecutivas)`);}
  if(k==='rvol'){const vals=c.rvol.filter(v=>v!=null).sort((a,b)=>a-b),hi2=Math.max(2,vals.length?vals[Math.floor(vals.length*.95)]*1.1:2);
   const SY=panel('Volumen relativo 20'+cand,'var(--an-rvol)',0,hi2,[{v:1,label:'1×',op:.5}],v=>v.toFixed(1)+'×');
   if(!vals.length)empty(SY,`${INSUFFICIENT} (volumen relativo: 21 velas consecutivas con volumen)`);
   else cs.forEach((q,i)=>{const v=c.rvol[i];if(v==null)return;const y=SY(Math.min(v,hi2));svg.append(sv('rect',{x:q.x-bw/2,y,width:bw,height:Math.max(0.5,SY(0)-y),fill:'var(--an-rvol)',opacity:v>=1?.85:.4}));});}
 }
 for(const tk of o.xTicks||[])svg.append(sv('text',{x:tk.x,y:H-8,fill:'currentColor','font-size':10,opacity:.8,text:tk.label}));
 const lastC=cs[c.closedN-1];
 svg.setAttribute('aria-label',`Análisis del bot: ${cs.length} velas del mismo activo; EMA 20 ${valText(c.ema20,c.closedN,fmt)}, EMA 50 ${valText(c.ema50,c.closedN,fmt)}${lastC?'; última vela cerrada '+o.timeLabel(lastC.t):''}.`);
 if(st.hoverIndex!=null)cross(key,st.hoverIndex);
}
function valText(vals,n,fmt){const lv=lastValue(vals,n);return lv&&lv.i===n-1?fmt(lv.v):INSUFFICIENT;}
// ---- legend: category, parameters, value, time, reading and role in the decision -------------------------------------
function reading(id,st){
 const o=st.opts,c=st.calc,n=c?c.closedN:0,fmt=o.fmt,cs=o.candles||[],tf=o.oneMinute?'':` Calculado aquí sobre velas de ${o.candleMinutes} min; la evaluación usó velas de 1 min.`;
 const v=a=>valAt(c&&c[a],n);
 if(id==='ema20'||id==='ema50'){const x=v(id),close=n?cs[n-1].c:null;
  return {value:x==null?INSUFFICIENT:fmt(x),read:x==null?'Sin valor reproducible en este rango.':`El cierre está ${close>x?'por encima':'por debajo'} de la ${id==='ema20'?'EMA 20':'EMA 50'}.`,
   role:`Interviene en la entrada (tendencia: cierre > EMA 20 > EMA 50 para largos, inverso para cortos)${id==='ema20'?' y en la salida por reversión (cierre cruza la EMA 20 con retorno de 5 min en contra)':''}. `+
    (c&&c.server?`Valor que calcula la política en el servidor${o.oneMinute?'':' al cierre de la última barra de 1 min de cada vela'}.`:c&&c.exact?'Reproduce el cálculo exacto de la política.':`Referencia sobre velas de ${o.candleMinutes} min.`)};}
 if(id==='rsi'){const x=v('rsi');return {value:x==null?INSUFFICIENT:n1(x),read:x==null?'':x>=70?'Sobrecompra (≥ 70): impulso alcista extendido.':x<=30?'Sobreventa (≤ 30): impulso bajista extendido.':x>=50?'Impulso alcista moderado (50–70).':'Impulso bajista moderado (30–50).',role:evalText('rsi')+tf};}
 if(id==='adx'){const x=v('adx'),pd=v('pdi'),md=v('mdi');return {value:x==null?INSUFFICIENT:`${n1(x)} · +DI ${n1(pd)} · −DI ${n1(md)}`,
  read:x==null?'':`${x<20?'Sin tendencia clara (< 20)':x<25?'Tendencia débil (20–25)':'Tendencia con fuerza (≥ 25)'}; ${pd>md?'+DI > −DI: presión alcista':'−DI > +DI: presión bajista'}.`,role:evalText('adx')+tf};}
 if(id==='atr'){const x=v('atr'),pc=v('atrPct'),cost=o.strategy&&o.strategy.costRT;return {value:x==null?INSUFFICIENT:`${fmt(x)} (${n2(pc)} %)`,
  read:x==null?'':`Rango verdadero medio de una vela.${cost!=null?` Costo estimado de ida y vuelta: ${(cost*100).toFixed(2)} % (${o.strategy.costNote}); movimiento típico estimado en el tiempo máximo de ${o.strategy.params.maxHold} min ≈ ${(pc*Math.sqrt(o.strategy.params.maxHold/(o.candleMinutes||1))).toFixed(2)} % (ATR × √velas), ${pc/100*Math.sqrt(o.strategy.params.maxHold/(o.candleMinutes||1))<cost?'por debajo del':'por encima del'} costo. Es una escala de volatilidad, no una previsión.`:''}`,role:evalText('atr')+tf};}
 if(id==='rvol'){const x=v('rvol');return {value:x==null?INSUFFICIENT:n2(x)+'×',read:x==null?'':x>=1.5?'Participación alta frente a las 20 velas previas.':x>=1?'Participación normal o algo mayor.':'Participación baja frente a las 20 velas previas.',role:evalText('rvol')+tf};}
 if(id==='bb'){const u=v('bbUp'),d=v('bbDn');return {value:u==null?INSUFFICIENT:`${fmt(d)} – ${fmt(u)}`,read:'Banda de dispersión de los últimos 20 cierres.',role:'Solo visual: nunca se evaluó como regla y no participa en las decisiones.'};}
 return {value:'—',read:'',role:''};
}
function renderLegend(key){
 const st=charts[key],o=st.opts,p=st.prefs,c=st.calc;
 if(o.sub)o.sub.textContent=`Mismas velas, mismo periodo y escala · ${o.candleMinutes?o.candleMinutes+' min':''}`;
 if(!o.legend)return;
 const when=c&&c.closedN?o.timeLabel(o.candles[c.closedN-1].t):'—';
 const groups=['strategy','candidate','visual'].map(cat=>{
  const items=INDICATORS.filter(i=>i.cat===cat).map(ind=>{const r=c?reading(ind.id,st):{value:INSUFFICIENT,read:'',role:''};
   const box=el('input',{type:'checkbox',checked:p[ind.id]?true:false,'aria-label':`Mostrar ${ind.label}`,onchange:e=>{p[ind.id]=!!e.target.checked;savePrefs(key,p);draw(key);}});
   return el('div',{class:'an-item '+cat},el('label',{class:'an-row'},box,el('span',{class:'an-swatch '+ind.id}),
     el('span',{class:'an-name',text:ind.label}),el('strong',{class:'an-val'+(r.value===INSUFFICIENT?' an-na':''),text:r.value})),
    el('small',{class:'an-params',text:`${ind.params} · vela cerrada ${when}`}),
    el('details',{class:'an-more'},el('summary',{text:'Lectura y participación'}),r.read?el('p',{text:r.read}):null,el('p',{text:r.role})));});
  return el('section',{class:'an-group'},el('h4',{},el('span',{class:'an-tag '+cat,text:CAT[cat]}),
    el('small',{text:cat==='strategy'?'intervienen en entradas y salidas':cat==='candidate'?'calculados y evaluados; no deciden (ocultos al inicio)':'ayuda de lectura; no decide'})),el('div',{class:'an-items'},...items));});
 const keys=el('div',{class:'an-keys'},
  el('span',{class:'an-k'},el('i',{class:'an-k-tri'}),'Ejecuciones reales/simuladas'),
  el('span',{class:'an-k'},el('i',{class:'an-k-dash entry'}),'Entrada'),
  el('span',{class:'an-k'},el('i',{class:'an-k-dash stop'}),'Stop'),
  el('span',{class:'an-k'},el('i',{class:'an-k-dash take'}),'Objetivo'),
  o.forming>=0?el('span',{class:'an-k'},el('i',{class:'an-k-forming'}),'Vela en formación (sin indicadores)'):null,
  c&&c.gaps?el('span',{class:'an-k',text:`${c.gaps} hueco(s) en las velas: los indicadores se reinician tras cada uno`}):null);
 o.legend.replaceChildren(...groups,keys);
 if(o.note&&!c)o.note.textContent='Sin velas guardadas suficientes: no se calcula ni se dibuja ningún indicador.';
 if(o.note&&c)o.note.textContent=(staleText(st)?staleText(st)+' ':'')+`Todo se calcula en este navegador con las velas cerradas de ${o.symbol||'este activo'} que muestra «Mercado» (misma respuesta del servidor, sin consultas adicionales al exchange) y se recalcula al cambiar de activo, mercado o rango. `+
  (c.server?'EMA 20 y EMA 50 son los valores que calcula la política en el servidor. ':c.exact?'EMA 20 y EMA 50 reproducen el cálculo exacto de la política. ':`EMA 20 y EMA 50 son una referencia sobre velas de ${o.candleMinutes} min. `)+
  `Los candidatos se evaluaron de forma aislada (${EVAL.report}): ninguno mejoró la estrategia actual y siguen en observación. Nada de este panel es una operación ejecutada ni una probabilidad de éxito.`+
  (o.forming>=0?' La última vela aún está en formación: se dibuja hueca y no entra en ningún cálculo.':'');
}
// ---- synchronised crosshair over both panels -----------------------------------------------------------------
function nearest(cs,x){let b=0,d=Infinity;for(let i=0;i<cs.length;i++){const e=Math.abs(cs[i].x-x);if(e<d){d=e;b=i;}}return b;}
function cross(key,i){const st=charts[key],o=st.opts,cs=o.candles||[];if(!cs[i])return;const x=cs[i].x;
 for(const s of [o.svg,o.left]){if(!s||!s.querySelector)continue;let ln=s.querySelector('.an-cross');const vb=(s.getAttribute('viewBox')||'0 0 0 0').split(' ').map(Number);
  if(!ln){ln=sv('line',{class:'an-cross',stroke:'currentColor','stroke-width':1,opacity:.8,'stroke-dasharray':'2 2','pointer-events':'none'});s.append(ln);}
  ln.setAttribute('x1',x);ln.setAttribute('x2',x);ln.setAttribute('y1',0);ln.setAttribute('y2',vb[3]);}
 if(o.hover){const c=st.calc,k=cs[i],f=o.fmt,v=a=>a&&a[i]!=null?f(a[i]):'—',p=st.prefs;
  const extra=[p.rsi?`RSI ${c.rsi[i]==null?'—':n1(c.rsi[i])}`:'',p.adx?`ADX ${c.adx[i]==null?'—':n1(c.adx[i])}`:'',p.atr?`ATR ${c.atrPct[i]==null?'—':n2(c.atrPct[i])+' %'}`:'',p.rvol?`Vol. rel. ${c.rvol[i]==null?'—':n2(c.rvol[i])+'×'}`:''].filter(Boolean).join(' · ');
  o.hover.textContent=`${o.timeLabel(k.t)}${i===o.forming?' (en formación)':''} · A ${f(k.o)} · Máx ${f(k.h)} · Mín ${f(k.l)} · C ${f(k.c)} · EMA 20 ${v(c.ema20)} · EMA 50 ${v(c.ema50)}${extra?' · '+extra:''}`;}}
function uncross(key){const st=charts[key],o=st.opts;st.hoverIndex=null;for(const s of [o.svg,o.left]){const ln=s&&s.querySelector&&s.querySelector('.an-cross');if(ln)ln.remove();}if(o.hover)o.hover.textContent='Pasa el cursor por cualquiera de los dos paneles para comparar la misma vela.';}
function bindHover(key){const st=charts[key],o=st.opts;
 for(const s of [o.svg,o.left]){if(!s||!s.addEventListener||s.dataset.anBound===key)continue;s.dataset.anBound=key;
  s.addEventListener('pointermove',e=>{const cur=charts[key].opts,cs=cur.candles||[];if(!cs.length||!charts[key].calc)return;const r=s.getBoundingClientRect();if(!r.width)return;
   const x=(e.clientX-r.left)/r.width*cur.geom.W;const i=nearest(cs,x);charts[key].hoverIndex=i;cross(key,i);});
  s.addEventListener('pointerleave',()=>uncross(key));}
 if(o.hover&&st.hoverIndex==null)o.hover.textContent='Pasa el cursor por cualquiera de los dos paneles para comparar la misma vela.';}
function clear(key){const st=charts[key];if(!st)return;const o=st.opts;for(const n of [o.svg,o.legend,o.rules])if(n)n.replaceChildren();if(o.note)o.note.textContent='';if(o.hover)o.hover.textContent='';st.calc=null;}

globalThis.PaperAnalysis={staleText,render,clear,RULES,POLICY_RULES,INSUFFICIENT,EVAL,DEFAULTS,_calc:{ema,botEma,bollinger,rsi,atr,adx,rvol,runsOf,perRun,compute,ruleRows:st=>ruleRows(st)}};
})();
