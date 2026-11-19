'use strict';
// MEXC spot/futures section. SIMULATED LOCAL execution only; no real orders exist in this code.
(()=>{
let market='spot',state=null,timer=null,visible=false,pendingId=null,pendingKey=null;
const STATUS={real_data:'Datos reales',simulated:'Simulado',pending:'Pendiente',not_in_api:'No ofrecido por la API'};
const FSIDE={1:'Abrir largo',2:'Cerrar corto',3:'Abrir corto',4:'Cerrar largo'};
const FTYPE={1:'Límite',2:'Post only',3:'IOC',4:'FOK',5:'Mercado'};
const t=v=>v==null||v===''?'—':String(v);
const when=v=>{if(!v)return '—';const d=new Date(v);return isNaN(d)?String(v):d.toLocaleString('es-MX',{timeZone:'America/Mexico_City'});};
function el(tag,attrs,...kids){const n=document.createElement(tag);for(const[k,v]of Object.entries(attrs||{})){if(k==='text')n.textContent=v;else if(k.startsWith('on'))n.addEventListener(k.slice(2),v);else if(v!==false&&v!=null)n.setAttribute(k,v===true?'':v);}for(const k of kids)if(k!=null)n.append(k);return n;}
function rows(id,list,cells,empty,cols){const body=$(id);body.replaceChildren(...(list.length?list.map(x=>el('tr',{},...cells(x).map(c=>c instanceof Node?el('td',{},c):el('td',{text:t(c)})))):[el('tr',{},el('td',{colspan:cols,text:empty}))]));}
function head(id,names){$(id).replaceChildren(el('tr',{},...names.map(n=>el('th',{text:n}))));}
function rid(){const a=new Uint8Array(12);crypto.getRandomValues(a);return 'ui-'+Array.from(a,b=>b.toString(16).padStart(2,'0')).join('');}

// Percent <-> fraction as decimal strings (no binary floating point): "2" <-> "0.02".
function pctToFraction(v){v=String(v).trim();if(!/^\d+(\.\d+)?$/.test(v))return null;const[i,f='']=v.split('.');const w=i.padStart(3,'0');const s=w.slice(0,-2)+'.'+w.slice(-2)+f;return s.replace(/^0+(?=\d)/,'').replace(/\.?0+$/,'')||'0';}
function fractionToPct(v){if(v==null||v==='')return '';const[i,f='']=String(v).split('.');const d=f+'00';const tail=d.slice(2).replace(/0+$/,'');return ((i+d.slice(0,2)).replace(/^0+(?=\d)/,'')||'0')+(tail?'.'+tail:'');}
const CFG_FIELDS=[['virtual_capital','Capital virtual total (USDT)','dec'],['futures_allocation','Asignado a futuros para margen (USDT)','dec'],
 ['per_entry_usd','Presupuesto máximo por entrada (USDT, exposición nominal + costos)','dec'],['max_open_positions','Límite global de posiciones','int'],
 ['stop_loss_pct','Pérdida por operación: stop sobre el precio (%)','pct'],['take_profit_pct','Take-profit (%)','pct'],['max_hold_minutes','Salida por tiempo (minutos)','int']];
function renderConfig(){
 const form=$('mexc-config-form'),cfg=state.config||{},key=JSON.stringify(cfg);
 if(!form.dataset.previewBound){form.addEventListener('input',budgetPreview);form.dataset.previewBound='1';}
 $('mexc-config-badge').textContent=state.config_error?'PENDIENTE':state.auto_start?'COMPLETA · ARRANQUE AUTOMÁTICO':'COMPLETA · ARRANQUE MANUAL';
 $('mexc-config-badge').classList.toggle('on',!state.config_error);
 if(form.dataset.key===key)return;form.dataset.key=key;
 const val=(k,kind)=>kind==='pct'?fractionToPct(cfg[k]):cfg[k]==null?(k==='per_entry_usd'?'10':''):String(cfg[k]);
 const spot=cfg.spot||{},fut=cfg.futures||{};
 const box=(name,label,checked)=>el('label',{class:'check'},el('input',{type:'checkbox',name,checked:!!checked}),' '+label);
 form.replaceChildren(...CFG_FIELDS.map(([k,label,kind])=>el('label',{text:label},el('input',{name:k,autocomplete:'off',inputmode:kind==='int'?'numeric':'decimal',value:val(k,kind)}))),
  box('spot_enabled','Spot habilitado',spot.enabled),el('label',{text:'Símbolos spot (separados por coma)'},el('input',{name:'spot_symbols',value:(spot.symbols||[]).join(', ')})),
  box('futures_enabled','Futuros habilitados',fut.enabled),el('label',{text:'Contratos de futuros (separados por coma)'},el('input',{name:'futures_symbols',value:(fut.symbols||[]).join(', ')})),
  el('label',{text:'Apalancamiento simulado (lo eliges tú)'},el('input',{name:'leverage',inputmode:'numeric',value:fut.leverage==null?'':String(fut.leverage)})),
  box('allow_short','Permitir cortos en futuros',fut.allow_short),
  box('daily_loss_limit_enabled','Limitar también la pérdida diaria global (opcional)',cfg.daily_loss_limit_enabled),
  el('label',{text:'Pérdida diaria máxima global (USDT; vacío si está desactivada)'},el('input',{name:'max_daily_loss',inputmode:'decimal',value:cfg.max_daily_loss==null?'':String(cfg.max_daily_loss)})),
  el('p',{class:'fine budget-preview',id:'mexc-budget-preview'}),
  el('label',{class:'check auto-start'},el('input',{type:'checkbox',name:'auto_start_on_connect',checked:!!cfg.auto_start_on_connect}),' Iniciar simulación automáticamente al conectar (solo simulador; nunca dinero real)'),
  el('button',{type:'submit',class:'primary',text:'Guardar configuración de simulación'}));
 budgetPreview();
}
function budgetPreview(){
 const f=$('mexc-config-form'),out=$('mexc-budget-preview');if(!f||!out||!f.elements.per_entry_usd)return;
 const b=parseFloat(f.elements.per_entry_usd.value),l=parseInt(f.elements.leverage.value,10),s=parseFloat(f.elements.stop_loss_pct.value);
 if(!(b>0)){out.textContent='';return;}
 const lev=l>0?l:null,parts=[`Cada entrada: exposición nominal + costos ≤ ${b} USDT en spot y en futuros.`];
 if(lev)parts.push(`Futuros x${lev}: margen ≈ ${(b/lev).toFixed(2)} USDT para esa misma exposición; el apalancamiento no amplía el presupuesto.`);
 if(lev&&s>0)parts.push(`Un stop a ${s}% del precio equivale a ≈ ${(s*lev).toFixed(2)}% del margen (más costos). El stop es un disparador: el precio de salida puede ser peor.`);
 out.textContent=parts.join(' ');
}
function readConfig(f){
 const g=k=>String(f.get(k)||'').trim(),n=k=>/^\d+$/.test(g(k))?Number(g(k)):null,list=k=>g(k).split(',').map(x=>x.trim().toUpperCase()).filter(Boolean);
  const daily=f.get('daily_loss_limit_enabled')==='on';
 const cfg={mode:'simulated_local',version:3,auto_start_on_connect:f.get('auto_start_on_connect')==='on',
  daily_loss_limit_enabled:daily,max_daily_loss:daily?(g('max_daily_loss')||null):null,
  spot:{enabled:f.get('spot_enabled')==='on',symbols:list('spot_symbols')},
  futures:{enabled:f.get('futures_enabled')==='on',symbols:list('futures_symbols'),leverage:n('leverage'),allow_short:f.get('allow_short')==='on'}};
 for(const[k,,kind]of CFG_FIELDS)cfg[k]=kind==='int'?n(k):kind==='pct'?pctToFraction(g(k)):(g(k)||null);
 return cfg;
}
function renderDecisions(m){
 const p=state.policy;$('mexc-policy').textContent=`Política ${p.version}: ${p.kind}. EMA${p.ema_fast}/EMA${p.ema_slow}, calentamiento ${p.warmup_bars} barras, spread máx. ${p.max_spread_bps} bps, rango ${p.range_bars}m máx. ${p.max_range}, enfriamiento ${p.cooldown_minutes} min. Modelo de acciones no usado. Sin condiciones cumplidas no hay órdenes.`;
 renderModel();
 rows('mexc-decisions',Object.entries(m.decisions||{}),([s,d])=>[s==='_session'?'Sesión':s,d.decision,(d.reasons||[]).join(' · '),d.order_status||'—',when(d.at)],'Sin decisiones todavía',5);
}
function renderModel(){
 const md=state.model||{},br=x=>x==null?'—':Number(x).toFixed(5);
 $('mexc-model-summary').textContent=`Decide ahora: ${state.policy.version} (reglas experimentales, sin probabilidades). Modelo neuronal cripto: no decide órdenes. Contrato de variables ${md.spot?.contract||'—'}; ningún candidato se activa sin evaluación única en la prueba sellada y tu decisión explícita.`;
 rows('mexc-model',['spot','futures'].filter(k=>md[k]),k=>{const s=md[k],c=s.candidate;const live=Object.values(s.data).reduce((a,v)=>a+v.bars.bars,0),back=Object.values(s.data).reduce((a,v)=>a+v.backfill.bars,0);
  const res=c&&c.results?Object.entries(c.results).map(([t,r])=>`${t}: ${br(r.validation.mlp.brier)} / ${br(r.validation.logistic.brier)} / ${br(r.validation.prior.brier)}${r.mlp_beats_references?' · MLP mejor en validación':' · MLP no supera referencias'}`).join(' | '):'—';
  return [k==='spot'?'Spot':'Futuros',`${live} / ${back} barras`,c?`${c.version} · ${c.status}`:'Ninguno',res,(s.needs.concat(c&&c.missing||[])).join(' · ')||'—'];},'Sin datos',5);
 $('mexc-model-commands').textContent='Histórico de futuros (solo GET público): python -m mexc.backfill --market futures --symbols BTC_USDT,SOL_USDT --days 30 · Entrenar candidato (no decide): python -m mexc.neural train --market futures --symbols BTC_USDT,SOL_USDT';
}
async function refresh(){
 if(!visible)return;
 try{state=await api('/api/mexc/state');render();}
 catch(e){$('mexc-action-result').textContent='MEXC: '+e.message;}
 finally{clearTimeout(timer);if(visible)timer=setTimeout(refresh,5000);}
}
function render(){
 if(!state)return;const m=state.markets[market];
 $('mexc-source').textContent=`Fuente: ${state.source}. Ejecución en venue simulado local. ${state.separation}`;
 $('mexc-real-reason').textContent='Modo real: '+m.real_mode.reason+(m.hold&&m.hold.hold?` · Pausa del propietario vigente: ${t(m.hold.reason)} (el arranque automático no la anula).`:'');
 for(const b of document.querySelectorAll('[data-mexc-market]'))b.classList.toggle('selected',b.dataset.mexcMarket===market);
 $('mexc-session-title').textContent=market==='spot'?'Spot simulado':'Futuros simulados';
 const badge=$('mexc-session-badge');badge.textContent=m.entries?'SIMULACIÓN ACTIVA':m.session?'SOLO SALIDAS':'APAGADA';badge.classList.toggle('on',!!m.entries);
 $('mexc-blockers').replaceChildren(...(m.blockers||[]).map(b=>el('li',{class:'fail',text:b})));
 $('mexc-observation').textContent=`Observación ${state.observing?'activa':'pausada'} · último ciclo ${when(state.last_poll)}`+(state.errors.length?' · Errores: '+state.errors.join(' | '):'');
 const a=m.account;
 $('mexc-account').replaceChildren(...(a?[['Saldo',`${a.balance} ${a.asset}`],['Disponible',`${a.available} ${a.asset}`],['Resultado realizado',a.realized],['Resultado del día',a.daily_realized]]
   .concat(market==='futures'?[['Financiación acumulada',a.funding]]:[]):[['Estado','Sin libro simulado: '+(m.blockers||[]).join('; ')]]).flatMap(([k,v])=>[el('dt',{text:k}),el('dd',{text:t(v)})]));
 $('mexc-quote-extra').textContent=market==='spot'?'Tamaño bid/ask':'Precio justo · financiación';
 rows('mexc-quotes',Object.entries(m.quotes||{}),([s,q])=>[s,q.bid,q.ask,market==='spot'?`${q.bid_qty} / ${q.ask_qty}`:`${q.fair} · ${q.funding_rate}`,when(q.received_at)],'Sin cotizaciones: inicia la observación MEXC',5);
 renderPositions(m);renderOrders(m);
 rows('mexc-fills',m.fills||[],f=>[when(f.at),f.symbol,f.direction==='buy'?'Compra':'Venta',f.qty,f.price,f.fee,f.liquidity,f.realized],'Sin ejecuciones simuladas',8);
 if(market==='spot'){head('mexc-rules-head',['Símbolo','Tipos','Paso cantidad','Decimales precio','Importe mínimo','Maker','Taker','En línea']);
  rows('mexc-rules',m.rules,r=>[r.symbol,r.order_types.join(', '),r.qty_step,r.price_decimals,r.min_quote,r.maker_fee,r.taker_fee,r.online?'sí':'no'],'Reglas no descargadas',8);}
 else{head('mexc-rules-head',['Contrato','Tamaño','Tick','Paso','Mín. contratos','Apal. máx. contrato','MMR','Taker simulado (detalle)','API']);
  rows('mexc-rules',m.rules,r=>[r.symbol,r.contract_size,r.price_unit,r.vol_unit,r.min_vol,r.max_leverage,r.mmr,`${r.taker_fee} (${r.detail_taker_fee})`,r.api_allowed&&r.enabled?'permitido':'no'],'Reglas no descargadas',9);}
 rows('mexc-inventory',Object.values(state.inventory),r=>[r.market,r.symbol,r.days,r.bars,when(r.last_bar)],'Diario vacío',5);
 $('mexc-events').replaceChildren(...(m.events||[]).map(e=>el('article',{},el('time',{text:when(e.at)}),el('p',{text:`${e.kind} · ${e.detail}`}))));
 $('mexc-config-note').textContent=`Archivo: ${state.config_path}. `+(state.config_error?state.config_error+(state.config_missing.length?' Faltan: '+state.config_missing.join(', '):''):'Configuración válida.');
 $('mexc-template').textContent=JSON.stringify(state.config,null,1);
 $('mexc-docs').textContent=`Documentación oficial revisada el ${state.docs_checked}. Simulado significa probado contra el venue local; no contra MEXC.`;
 rows('mexc-capabilities',state.capabilities,c=>[c.area,c.function,c.api,STATUS[c.status]||c.status,c.verification||'—'],'',5);
 buildForm(m);renderConfig();renderDecisions(m);
}
function renderPositions(m){
 const p=m.account?.positions||[];
 if(market==='spot'){head('mexc-positions-head',['Activo','Cantidad','Coste','Medio','Valor bid','No realizado','Stop local','Take local']);
  rows('mexc-positions',p,x=>[x.symbol,x.qty,x.cost,x.average,x.value,x.unrealized,x.stop,x.take],'Sin tenencias simuladas',8);$('mexc-tpsl-form').hidden=true;return;}
 head('mexc-positions-head',['Contrato','Lado','Contratos','Entrada','Exposición nominal','Margen','Apal.','Costos de entrada','Presupuesto usado','Stop','Stop sobre precio','Pérdida en stop sobre margen','Pérdida estimada en stop','TP','Precio justo','No realizado','Liquidación estimada','Financiación']);
 rows('mexc-positions',p,x=>[x.symbol,x.side==='long'?'Largo':'Corto',x.vol,x.entry,x.nominal,x.margin,x.leverage?'x'+x.leverage:'—',x.entry_fee,x.entry_budget_used,x.stop,x.stop_move_pct==null?'—':x.stop_move_pct+'%',x.stop_pct_of_margin==null?'—':x.stop_pct_of_margin+'%',x.est_loss_at_stop,x.take,x.fair,x.unrealized,x.liquidation_estimate,x.funding],'Sin posiciones simuladas',18);
 const f=$('mexc-tpsl-form');f.hidden=!p.length;if(!p.length||f.dataset.built===String(p.length))return;f.dataset.built=String(p.length);
 f.replaceChildren(el('label',{text:'Posición'},el('select',{name:'position'},...p.map(x=>el('option',{value:`${x.symbol}|${x.side}`,text:`${x.symbol} ${x.side}`})))),
  el('label',{text:'Stop-loss (precio justo)'},el('input',{name:'stop',inputmode:'decimal'})),el('label',{text:'Take-profit'},el('input',{name:'take',inputmode:'decimal'})),
  el('button',{type:'submit',text:'Guardar TP/SL simulado'}));
}
function renderOrders(m){
 rows('mexc-orders',m.orders||[],o=>{const p=o.payload,open=['new','partially_filled'].includes(o.status);
  const detail=market==='spot'?`${p.side} ${p.type} ${p.quantity}${p.price?' @ '+p.price:''}`:`${FSIDE[p.side]} ${FTYPE[p.type]} ${p.vol} @ ${p.price}${p.leverage?' x'+p.leverage:''}`;
  return [when(o.created_at),o.symbol,detail,o.status+(o.reason?' · '+o.reason:''),o.filled,o.origin,o.client_id,open?el('button',{type:'button',text:'Cancelar',onclick:()=>cancel(o.request_id)}):''];},'Sin órdenes simuladas',8);
}
function field(name,label,attrs){return el('label',{text:label},el('input',Object.assign({name,autocomplete:'off',inputmode:'decimal'},attrs||{})));}
function select(name,label,options){return el('label',{text:label},el('select',{name},...options.map(([v,txt])=>el('option',{value:v,text:txt}))));}
function buildForm(m){
 const form=$('mexc-order-form'),key=market+'|'+m.symbols.join(',');if(form.dataset.key===key)return;form.dataset.key=key;
 const symbols=select('symbol','Símbolo',m.symbols.map(s=>[s,s]));
 const common=[el('label',{class:'check'},el('input',{type:'checkbox',name:'confirm'}),' Confirmo que es una orden SIMULADA local; no se envía a MEXC'),el('button',{type:'submit',class:'primary',text:'Enviar orden simulada'})];
 if(market==='spot')form.replaceChildren(symbols,select('side','Lado',[['BUY','Compra'],['SELL','Venta']]),select('type','Tipo',[['LIMIT','Límite'],['MARKET','Mercado'],['LIMIT_MAKER','Límite maker']]),
  field('quantity','Cantidad base'),field('price','Precio (límite)'),field('quote_qty','Importe USDT (compra a mercado)'),field('stop_price','Stop local (opcional)'),field('take_price','Take local (opcional)'),...common);
 else form.replaceChildren(symbols,select('side','Acción',Object.entries(FSIDE)),select('type','Tipo',Object.entries(FTYPE)),field('vol','Contratos',{inputmode:'numeric'}),field('price','Precio (no mercado)'),
  field('leverage','Apalancamiento (lo eliges tú)',{inputmode:'numeric'}),field('stop_loss_price','Stop-loss'),field('take_profit_price','Take-profit'),...common);
}
async function send(path,body,out){
 try{const r=await api(path,'POST',Object.assign({market},body));$(out).textContent=r.error||'Registrado (simulación).';if(r.state){state=r.state;render();}else refresh();return r;}
 catch(e){$(out).textContent=e.message;return null;}
}
async function cancel(id){await send('/api/mexc/cancel',{id},'mexc-order-result');}
$('mexc-order-form').addEventListener('submit',async ev=>{
 ev.preventDefault();const f=new FormData(ev.target);
 if(!f.get('confirm')){$('mexc-order-result').textContent='Marca la confirmación de orden simulada.';return;}
 const order={};for(const[k,v]of f.entries())if(k!=='confirm'&&String(v).trim()!=='')order[k]=String(v).trim();
 const key=JSON.stringify([market,order]);if(key!==pendingKey){pendingKey=key;pendingId=rid();}
 const r=await send('/api/mexc/order',{id:pendingId,order},'mexc-order-result');
 if(r&&r.order){$('mexc-order-result').textContent=`Orden simulada ${r.order.status}${r.order.repeated?' (misma solicitud, sin duplicar)':''}${r.order.reason?' · '+r.order.reason:''}`;pendingKey=pendingId=null;ev.target.reset();}
});
$('mexc-tpsl-form').addEventListener('submit',async ev=>{
 ev.preventDefault();const f=new FormData(ev.target);const[symbol,side]=String(f.get('position')).split('|');
 await send('/api/mexc/protection',{symbol,side,stop:f.get('stop')||null,take:f.get('take')||null},'mexc-order-result');
});
$('mexc-config-form').addEventListener('submit',async ev=>{ev.preventDefault();
 try{const r=await api('/api/mexc/config','POST',{config:readConfig(new FormData(ev.target))});$('mexc-config-result').textContent='Configuración guardada.';$('mexc-config-form').dataset.key='';state=r.state;render();}
 catch(e){$('mexc-config-result').textContent=e.message;}});
for(const b of document.querySelectorAll('[data-mexc-market]'))b.addEventListener('click',()=>{market=b.dataset.mexcMarket;$('mexc-order-form').dataset.key='';$('mexc-tpsl-form').dataset.built='';pendingKey=pendingId=null;render();});
for(const b of document.querySelectorAll('[data-mexc-action]'))b.addEventListener('click',()=>send('/api/mexc/control',{action:b.dataset.mexcAction},'mexc-action-result'));
globalThis.PaperMexc={
 setView(name){visible=name==='mexc';clearTimeout(timer);if(visible)refresh();},
 clear(){visible=false;clearTimeout(timer);state=null;pendingId=pendingKey=null;
  for(const id of ['mexc-quotes','mexc-positions','mexc-orders','mexc-fills','mexc-rules','mexc-inventory','mexc-events','mexc-capabilities','mexc-account','mexc-blockers','mexc-order-form','mexc-tpsl-form','mexc-config-form','mexc-decisions','mexc-model'])$(id).replaceChildren();$('mexc-config-form').dataset.key='';
  for(const id of ['mexc-action-result','mexc-order-result','mexc-template','mexc-config-note','mexc-observation','mexc-config-result','mexc-policy','mexc-model-summary','mexc-model-commands'])$(id).textContent='';
  $('mexc-order-form').dataset.key='';}
};
})();
