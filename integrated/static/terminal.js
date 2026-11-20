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
 const W=900,H=400,L=6,R=70,T=10,B=24,VOL=64,PH=H-T-B-VOL-6,PW=W-L-R;svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
 const cs=d.candles;
 const pos=S.portfolio.positions.find(p=>p.symbol===d.symbol&&p.market===d.market);
 const q=d.prices,ageS=pos&&pos.quote_age_s;
 $('mx-prices').replaceChildren(priceLine('Último precio',q.last,q.last_basis),priceLine('Precio justo',q.fair,d.market==='futures'?'base de stop y take-profit; también del margen':'no existe en spot'),
  priceLine('Valoración de salida',pos?pos.valuation_price:(d.market==='futures'?q.bid:q.bid),pos?pos.valuation_basis:'bid del libro (referencia de venta)'),
  el('div',{class:'mx-price'},el('span',{text:'Actualizado'}),el('strong',{text:hm(q.quote_at),class:ageS!=null&&ageS>90?'neg':false}),el('small',{text:`cotización · barras hasta ${hm(d.last_bar_close_at)} · gráfica ${hm(d.generated_at)}`})));
 if(!cs.length){svg.append(sv('text',{x:20,y:60,fill:'currentColor','font-size':14,text:'Sin barras guardadas para este activo y rango todavía.'}));$('mx-chart-note').textContent=d.source;return;}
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
}
async function loadInspect(key,symbol){
 inspectAt=Date.now();inspectKey=key;
 try{inspectData=await api(`/api/mexc/inspect?market=futures&symbol=${encodeURIComponent(symbol)}`);drawBrain();}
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
 brainVisible(v){visibleBrain=!!v;inspectKey='';if(S&&v)renderBrain();},
 clear(){S=null;chartData=equity=inspectData=null;prev={};sel={market:null,symbol:null,pinned:false};chartKey=equityKey=inspectKey='';
  for(const id of ['mx-tiles','mx-pos-body','mx-assets','mx-status','mx-blockers','mx-chart','mx-equity-svg','mx-brain-svg','mx-prices','mx-universe-form','mx-learning-form','mx-learning-summary','mx-learning-versions','mx-universe-counts','mx-brain-roles'])$(id).replaceChildren();
  for(const id of ['mx-action-result','mx-chart-note','mx-pos-note','mx-valuation-note','mx-errors','mx-equity-note','mx-brain-note'])$(id).textContent='';}
};
})();
