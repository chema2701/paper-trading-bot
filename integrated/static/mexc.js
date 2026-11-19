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

async function refresh(){
 if(!visible)return;
 try{state=await api('/api/mexc/state');render();}
 catch(e){$('mexc-action-result').textContent='MEXC: '+e.message;}
 finally{clearTimeout(timer);if(visible)timer=setTimeout(refresh,5000);}
}
function render(){
 if(!state)return;const m=state.markets[market];
 $('mexc-source').textContent=`Fuente: ${state.source}. Ejecución en venue simulado local. ${state.separation}`;
 $('mexc-real-reason').textContent='Modo real: '+m.real_mode.reason;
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
 $('mexc-config-note').textContent=(m.configured?`Configuración ${market} completa en ${state.config_path}.`:`Configuración ${market} pendiente. Faltan: ${m.missing.join(', ')}. Archivo: ${state.config_path}. Ningún valor se asume.`)+(state.config_error?' '+state.config_error:'');
 $('mexc-template').textContent=JSON.stringify(state.template,null,1);
 $('mexc-docs').textContent=`Documentación oficial revisada el ${state.docs_checked}. Simulado significa probado contra el venue local; no contra MEXC.`;
 rows('mexc-capabilities',state.capabilities,c=>[c.area,c.function,c.api,STATUS[c.status]||c.status,c.verification||'—'],'',5);
 buildForm(m);
}
function renderPositions(m){
 const p=m.account?.positions||[];
 if(market==='spot'){head('mexc-positions-head',['Activo','Cantidad','Coste','Medio','Valor bid','No realizado','Stop local','Take local']);
  rows('mexc-positions',p,x=>[x.symbol,x.qty,x.cost,x.average,x.value,x.unrealized,x.stop,x.take],'Sin tenencias simuladas',8);$('mexc-tpsl-form').hidden=true;return;}
 head('mexc-positions-head',['Contrato','Lado','Contratos','Entrada','Margen aislado','Apal.','Precio justo','No realizado','Liquidación estimada','SL','TP','Financiación']);
 rows('mexc-positions',p,x=>[x.symbol,x.side==='long'?'Largo':'Corto',x.vol,x.entry,x.margin,x.leverage,x.fair,x.unrealized,x.liquidation_estimate,x.stop,x.take,x.funding],'Sin posiciones simuladas',12);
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
for(const b of document.querySelectorAll('[data-mexc-market]'))b.addEventListener('click',()=>{market=b.dataset.mexcMarket;$('mexc-order-form').dataset.key='';$('mexc-tpsl-form').dataset.built='';pendingKey=pendingId=null;render();});
for(const b of document.querySelectorAll('[data-mexc-action]'))b.addEventListener('click',()=>send('/api/mexc/control',{action:b.dataset.mexcAction},'mexc-action-result'));
globalThis.PaperMexc={
 setView(name){visible=name==='mexc';clearTimeout(timer);if(visible)refresh();},
 clear(){visible=false;clearTimeout(timer);state=null;pendingId=pendingKey=null;
  for(const id of ['mexc-quotes','mexc-positions','mexc-orders','mexc-fills','mexc-rules','mexc-inventory','mexc-events','mexc-capabilities','mexc-account','mexc-blockers','mexc-order-form','mexc-tpsl-form'])$(id).replaceChildren();
  for(const id of ['mexc-action-result','mexc-order-result','mexc-template','mexc-config-note','mexc-observation'])$(id).textContent='';
  $('mexc-order-form').dataset.key='';}
};
})();
