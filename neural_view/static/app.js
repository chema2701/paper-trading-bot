'use strict';
const $ = id => document.getElementById(id);
const names = {SPY:'S&P 500 · ETF',QQQ:'Nasdaq 100 · ETF',DIA:'Dow Jones · ETF',IWM:'Russell 2000 · ETF',VTI:'Mercado total · ETF',VOO:'S&P 500 · ETF',IVV:'S&P 500 · ETF',RSP:'S&P equiponderado · ETF',XLK:'Tecnología · ETF',XLF:'Finanzas · ETF',XLE:'Energía · ETF',XLV:'Salud · ETF',XLI:'Industria · ETF',XLP:'Consumo básico · ETF',XLY:'Consumo discrecional · ETF',XLU:'Servicios públicos · ETF',XLB:'Materiales · ETF',XLRE:'Bienes raíces · ETF',XLC:'Comunicación · ETF',TLT:'Bonos a largo plazo · ETF',IEF:'Bonos del Tesoro · ETF',SHY:'Bonos a corto plazo · ETF',BND:'Bonos agregados · ETF',GLD:'Oro · ETF',IAU:'Oro · ETF',SLV:'Plata · ETF',USO:'Petróleo · ETF',AAPL:'Apple · Tecnología',MSFT:'Microsoft · Tecnología',NVDA:'NVIDIA · Tecnología',AMZN:'Amazon · Consumo',GOOGL:'Alphabet · Comunicación',META:'Meta · Comunicación','BRK.B':'Berkshire Hathaway · Finanzas',JPM:'JPMorgan Chase · Finanzas',V:'Visa · Pagos',MA:'Mastercard · Pagos',UNH:'UnitedHealth · Salud',JNJ:'Johnson & Johnson · Salud',PG:'Procter & Gamble · Consumo',HD:'Home Depot · Consumo',COST:'Costco · Consumo',WMT:'Walmart · Consumo',KO:'Coca-Cola · Consumo',PEP:'PepsiCo · Consumo'};
const labels = {candidato:'Candidato',esperar:'En espera',descartar:'Descartado'};
const classes = {candidato:'candidate',esperar:'waiting',descartar:'discard'};
let csrf = null, state = null, selected = 'SPY', period = '252', descending = true;
let history = null, historyKey = '', historyRequest = 0, serverReceived = 0, serverTime = 0;
let connected = false, activeView = 'neural';
const dateFormat = new Intl.DateTimeFormat('es-MX',{dateStyle:'medium',timeStyle:'medium',timeZone:'America/Mexico_City'});
const moneyFormat = new Intl.NumberFormat('es-MX',{style:'currency',currency:'USD',maximumFractionDigits:2});
function date(value){if(!value)return 'No disponible';const d=new Date(value);return Number.isFinite(d.getTime())?dateFormat.format(d):'No disponible';}
function money(value){return value===null||value===undefined||!Number.isFinite(Number(value))?'—':moneyFormat.format(Number(value));}
function metric(value,suffix='',factor=1){return value===null||value===undefined||!Number.isFinite(Number(value))?'—':(Number(value)*factor).toFixed(2)+suffix;}
function element(tag,className,text){const e=document.createElement(tag);if(className)e.className=className;if(text!==undefined)e.textContent=text;return e;}
function currentAge(){return !state?.observed_at?null:(serverTime+performance.now()-serverReceived-new Date(state.observed_at).getTime())/1000;}
function ageText(age){if(age===null||!Number.isFinite(age))return 'Sin observación';if(age<0)return 'Revisar reloj';if(age<60)return `Hace ${Math.floor(age)} s`;if(age<3600)return `Hace ${Math.floor(age/60)} min`;if(age<86400)return `Hace ${Math.floor(age/3600)} h`;return `Hace ${Math.floor(age/86400)} días`;}
function decisionBadge(decision){return element('span','decision '+(classes[decision]||'waiting'),labels[decision]||'Sin datos');}
async function api(path,method='GET',data=null){
  const options={method,credentials:'same-origin',cache:'no-store',headers:{}};
  if(method!=='GET'){options.headers['Content-Type']='application/json';if(csrf)options.headers['X-CSRF-Token']=csrf;options.body=JSON.stringify(data||{});}
  const response=await fetch(path,options);
  let body;try{body=await response.json();}catch{throw new Error('El panel no devolvió una respuesta válida.');}
  if(response.status===401 && path!=='/api/session/login'){showLogin('La sesión venció. Inicia sesión nuevamente.');throw new Error('Sesión vencida');}
  if(!response.ok)throw new Error(body.error||'No se pudo completar la solicitud.');
  return body;
}

function showLogin(message=''){
  csrf=null;state=null;history=null;historyKey='';connected=false;
  if(typeof clearNeural==='function')clearNeural();
  $('app').hidden=true;$('login').hidden=false;$('login-error').textContent=message;
  $('model-rows').replaceChildren();$('model-outcomes').replaceChildren();
  $('asset-rows').replaceChildren();$('positions-rows').replaceChildren();$('orders-rows').replaceChildren();$('fills-rows').replaceChildren();$('result-cards').replaceChildren();$('events').replaceChildren();$('chart').replaceChildren();
}
async function poll(){
  if(!csrf)return;
  try{
    state=await api('/api/state');serverTime=new Date(state.server_time).getTime();serverReceived=performance.now();connected=true;
    $('network-banner').hidden=true;$('api-dot').classList.remove('offline');$('api-status').textContent='Servidor del panel conectado';
    render();
  }catch{
    if(!csrf)return;
    connected=false;$('network-banner').hidden=false;$('api-dot').classList.add('offline');$('api-status').textContent='Sin conexión al panel';
    $('start').disabled=true;$('pause').disabled=true;renderFreshness();
  }
}
function renderFreshness(){
  if(!state)return;
  if(state.neural_explorer){
    $('source-title').textContent=state.neural_explorer.capture.available?'Consulta de captura verificada · sin datos en vivo':'Artefacto local verificado · sin captura de datos';
    $('source-description').textContent='La fecha original se conserva. No existe un trabajador de mercado en esta vista. Los datos no son actuales.';
    $('last-update').textContent='Corte de la captura: '+date(state.observed_at)+' · hora de Ciudad de México';
    renderModelFreshness();return;
  }
  const age=currentAge(),expired=!connected||state.stale||age===null||age>60;
  const title=$('source-title'),description=$('source-description'),banner=$('source-banner');
  banner.className='notice';
  if(state.origin==='historical'){
    title.textContent='Captura histórica · datos de una observación anterior';
    description.textContent=`${date(state.observed_at)} · ${ageText(age)}. No representa el estado actual. `+(state.refresh.source_origin==='live'?'Inicia la actualización para consultar Alpaca.':'Releer la captura no descarga datos nuevos.');
  }else if(state.origin==='simulation'){
    banner.classList.add('demo');title.textContent='SIMULACIÓN LOCAL · sin datos reales de cartera';
    description.textContent='El gráfico y las señales son sintéticos para probar la interfaz. No hay conexión a Alpaca.';
  }else if(expired){
    title.textContent=state.observed_at?'Observación desactualizada · consulta detenida o pendiente':'Datos de Alpaca no disponibles';
    description.textContent=state.error||`${date(state.observed_at)} · ${ageText(age)}. No se presentan como datos actuales.`;
  }else{
    banner.classList.add('live');title.textContent='Observación reciente · Alpaca '+(state.source||'').split('/').pop().toUpperCase();
    description.textContent=`${date(state.observed_at)} · ${ageText(age)}. Cotizaciones de una sola fuente; candidatos no son órdenes.`;
  }
  if(state.error && state.origin!=='live')description.textContent+=' '+state.error;
  $('last-update').textContent='Última observación: '+date(state.observed_at)+' · '+ageText(age);
  renderModelFreshness();
}
function render(){
  $('login').hidden=true;$('app').hidden=false;
  renderFreshness();
  $('start').disabled=state.refresh.enabled||!connected;$('pause').disabled=!state.refresh.enabled||!connected;
  $('refresh-badge').textContent=state.refresh.in_progress?'CONSULTANDO':state.refresh.enabled?'ACTIVO':'PAUSADO';
  $('refresh-badge').className='pill '+(state.refresh.enabled?'active':'neutral');
  $('refresh-text').textContent=state.refresh.in_progress?'Actualizando una observación compartida…':state.refresh.enabled?'Actualización del análisis en curso':'Actualización del análisis detenida';
  $('refresh-hint').textContent=state.refresh.source_origin==='historical'?'Fuente: captura local. La fecha de los datos se conserva.':`Una consulta compartida cada ${state.refresh.interval_seconds} s. Pausar no cancela órdenes.`;
  $('stat-universe').textContent=state.universe.length;
  $('stat-analyzed').textContent=state.ranking.length?`${state.ranking.length} activos en la observación`:'Sin observación disponible';
  $('stat-candidates').textContent=state.ranking.length?state.counts.candidato:'—';
  $('stat-market').textContent=state.origin==='simulation'?'Simulado':state.market?.is_open===true?'Abierto':state.market?.is_open===false?'Cerrado':'—';
  $('stat-market-note').textContent=state.origin==='simulation'?'No consulta el reloj de Alpaca':state.stale?'Estado en la última observación':'Según reloj del proveedor';
  $('stat-risk').textContent=`${state.risk.pending_limits.length} límites pendientes`;
  $('source-label').textContent=state.origin==='simulation'?'SIMULADO':state.source||'Sin fuente';
  $('rows-total').textContent=state.universe.length;
  renderTable();renderDetail();renderFinance();renderEvents();renderModel();
  if(state.neural_explorer){
    document.querySelector('.control-bar').hidden=true;
    $('start').disabled=true;$('pause').disabled=true;
    $('stat-market-note').textContent='Estado actual desconocido; consulta de captura';
    $('stat-market').textContent='—';
    $('model-connection').textContent='Consulta de captura inmutable. Sin observación activa, trabajador de mercado o nuevas consultas.';
    if(typeof renderNeural==='function')renderNeural(state.neural_explorer);
  }
}
function mainReason(row){
  if(row.decision==='candidato')return 'Cumple las reglas';
  const failures=row.reasons.filter(r=>r.includes('no cumple')||r.includes('inferior al umbral'));
  return (failures[0]||row.reasons[0]||'Sin datos').replace('Tendencia: cierre > SMA rápida > SMA lenta y SMA rápida creciente: no cumple','Tendencia insuficiente').replace(': no cumple',' insuficiente');
}
function renderTable(){
  if(!state)return;
  const term=$('search').value.trim().toLocaleLowerCase('es'),filter=$('decision-filter').value;
  let rows=state.ranking.length?state.ranking:state.universe.map(symbol=>({symbol,score:null,decision:null,reasons:['Sin observación verificada'],metrics:{}}));
  rows=rows.filter(r=>(filter==='all'||r.decision===filter)&&`${r.symbol} ${names[r.symbol]||''}`.toLocaleLowerCase('es').includes(term));
  rows.sort((a,b)=>{const av=a.score!==null&&a.score_calculated!==false,bv=b.score!==null&&b.score_calculated!==false;if(av!==bv)return av?-1:1;return ((a.score??-1)-(b.score??-1))*(descending?-1:1)||a.symbol.localeCompare(b.symbol);});
  $('sort-score').textContent='Puntuación '+(descending?'↓':'↑');
  const fragment=document.createDocumentFragment();
  for(const row of rows){
    const calculated=row.score!==null&&row.score_calculated!==false;
    const tr=element('tr',row.symbol===selected?'selected':'');tr.tabIndex=0;tr.setAttribute('aria-label',`${row.symbol}, ${labels[row.decision]||'sin datos'}, puntuación ${calculated?row.score:'no calculada'}`);tr.setAttribute('aria-selected',String(row.symbol===selected));
    const nameCell=element('td'),ticker=element('div','ticker-cell');ticker.append(element('span','ticker-icon',row.symbol.slice(0,2)));
    const label=element('div');label.append(element('div','ticker-label',row.symbol),element('div','ticker-name',names[row.symbol]||'Acción o ETF'));ticker.append(label);nameCell.append(ticker);
    const scoreCell=element('td'),score=element('div','score-cell',calculated?row.score.toFixed(2):'—');
    if(calculated){const meter=element('meter','score-meter');meter.min=0;meter.max=100;meter.value=row.score;meter.setAttribute('aria-label',`Puntuación ${row.score}`);score.append(meter);}scoreCell.append(score);
    const decision=element('td');decision.append(decisionBadge(row.decision));
    const reason=element('td','reason-col');const text=element('div','reason-text',mainReason(row));text.title=row.reasons.join('; ');reason.append(text);
    tr.append(nameCell,scoreCell,decision,reason);
    const choose=()=>{selected=row.symbol;historyKey='';renderTable();renderDetail();if(matchMedia('(max-width:900px)').matches)$('asset-detail').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});};
    tr.addEventListener('click',choose);tr.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();choose();}});fragment.append(tr);
  }
  $('asset-rows').replaceChildren(fragment);$('no-results').hidden=rows.length!==0;
  $('rows-shown').textContent=`${rows.length} de ${state.universe.length} activos`;
}
function renderDetail(){
  const row=state.ranking.find(r=>r.symbol===selected);
  $('selected-icon').textContent=selected.slice(0,2);$('selected-symbol').textContent=selected;$('selected-name').textContent=names[selected]||'Acción o ETF de EE. UU.';
  const badge=decisionBadge(row?.decision);badge.id='selected-decision';$('selected-decision').replaceWith(badge);
  $('selected-price').textContent=money(state.model_observation?row?.metrics?.last_price:row?.metrics?.ask);$('selected-source').textContent=state.origin==='simulation'?'SIMULADO':state.source||'Sin datos';
  $('price-label').textContent=state.model_observation?'Cierre de barra · no es precio de ejecución':state.origin==='simulation'?'Ask simulado':'Ask en la observación';
  $('selected-score').textContent=row&&row.score_calculated!==false?row.score.toFixed(2)+' / 100':'—';
  const list=[];
  for(const reason of row?.reasons||['No hay una observación verificada para este activo.']){
    const fail=reason.includes('no cumple')||reason.includes('inferior')||reason.includes('antigua');
    const li=element('li');li.append(element('span',fail?'fail':'check',fail?'○':'✓'),element('span','',reason));list.push(li);
  }
  $('selected-reasons').replaceChildren(...list);
  $('metric-momentum').textContent=metric(row?.metrics?.momentum,'%',100);$('metric-volatility').textContent=metric(row?.metrics?.volatility,'%',100);$('metric-spread').textContent=metric(row?.metrics?.spread_bps,' pb');
  const key=selected+'|'+state.observed_at+'|'+state.origin;
  if(key!==historyKey){historyKey=key;loadHistory(selected,key);}
  renderModelDetail();
}
async function loadHistory(symbol,key){
  const request=++historyRequest;history=null;$('chart').setAttribute('hidden','');$('chart-empty').hidden=false;$('chart-caption').textContent='Consultando la caché del panel…';
  try{const result=await api('/api/history/'+encodeURIComponent(symbol));if(request!==historyRequest||key!==historyKey)return;history=result;drawChart();}
  catch{if(request!==historyRequest)return;$('chart-caption').textContent='Histórico no disponible. Revisa la conexión al panel.';}
}
function svg(tag,attrs,text){const e=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(text!==undefined)e.textContent=text;return e;}
function drawChart(){
  if(!history)return;
  let rows=history.bars||[];if(period!=='all')rows=rows.slice(-Number(period));
  $('chart-empty').hidden=rows.length>1;$('chart').toggleAttribute('hidden',rows.length<2);
  if(rows.length<2){$('chart-caption').textContent=history.reason||'Sin una serie histórica verificada';return;}
  const values=rows.map(r=>r.close),min=Math.min(...values),max=Math.max(...values),padding=Math.max((max-min)*.15,.5),low=min-padding,high=max+padding;
  const X=38,Y=15,W=493,H=205;
  const points=rows.map((r,i)=>[X+i/(rows.length-1)*W,Y+H-(r.close-low)/(high-low)*H]);
  const path=points.map((p,i)=>(i?'L':'M')+p.map(n=>n.toFixed(2)).join(',')).join(' ');
  const nodes=[];
  for(let i=0;i<4;i++){const y=Y+i*H/3;nodes.push(svg('line',{x1:X,y1:y,x2:X+W,y2:y,class:'chart-grid'}),svg('text',{x:X+W+10,y:y+4,class:'chart-label'},(high-i*(high-low)/3).toFixed(0)));}
  nodes.push(svg('path',{d:path+` L${X+W},${Y+H} L${X},${Y+H} Z`,class:'chart-area'}),svg('path',{d:path,class:'chart-line'}));
  const last=points[points.length-1];nodes.push(svg('circle',{cx:last[0],cy:last[1],r:4.5,class:'chart-point'}));
  nodes.push(svg('text',{x:X,y:248,class:'chart-label'},rows[0].date),svg('text',{x:X+W,y:248,'text-anchor':'end',class:'chart-label'},rows[rows.length-1].date));
  $('chart').replaceChildren(...nodes);
  $('chart-caption').textContent=(history.origin==='simulation'?'SIMULADO · ':history.stale?'Histórico · ':'')+`${rows.length} cierres diarios ajustados · ${history.source} · hasta ${rows[rows.length-1].date}`;
}
function fillTable(id,rows,values){
  const elements=rows.map(row=>{const tr=element('tr');for(const value of values(row))tr.append(element('td','',value??'—'));return tr;});
  if(!elements.length){const tr=element('tr'),td=element('td','','Sin registros en la observación verificada.');td.colSpan=6;tr.append(td);elements.push(tr);}$(id).replaceChildren(...elements);
}
function renderFinance(){
  const f=state.finance;$('finance-unavailable').hidden=f.verified;$('finance-verified').hidden=!f.verified;
  $('finance-reason').textContent=f.reason+'. Ausencia de datos no significa saldo o posiciones cero.';
  if(!f.verified)return;
  $('finance-time').textContent=(f.stale?'OBSERVACIÓN NO ACTUAL · ':'Verificado · ')+date(f.observed_at)+'. Resultado realizado no disponible sin contabilidad completa.';
  const cards=[];
  for(const [label,value] of [['EFECTIVO',f.results?.cash],['PATRIMONIO',f.results?.equity],['NO REALIZADO',f.results?.unrealized_pnl],['REALIZADO',f.results?.realized_pnl]]){
    const card=element('article','stat');card.append(element('span','stat-label',label));const v=element('div');v.append(element('strong','word-stat',value===null?'No disponible':money(value)));card.append(v,element('p','',f.stale?'Última observación, no actual':'Fuente: Alpaca Paper'));cards.push(card);
  }$('result-cards').replaceChildren(...cards);
  fillTable('positions-rows',f.positions,p=>[p.symbol,p.qty,money(p.average_price),money(p.market_value),money(p.unrealized_pnl)]);
  fillTable('orders-rows',f.orders.slice(0,50),o=>[o.symbol,o.side==='buy'?'Compra':'Venta',o.type,o.status,o.qty,o.filled_qty]);
  fillTable('fills-rows',f.fills.slice(-50).reverse(),x=>[x.symbol,x.side==='buy'?'Compra':'Venta',x.qty,money(x.price),date(x.at)]);
}
function renderEvents(){
  $('events').replaceChildren(...state.events.map(e=>{const row=element('div','event '+e.kind);row.append(element('span','event-dot'));const text=element('div');text.append(element('p','',e.message),element('time','',date(e.at)));row.append(text);return row;}));
}
document.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>{
  activeView=button.dataset.view;document.querySelectorAll('.view').forEach(v=>v.hidden=v.id!=='view-'+activeView);
  document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b===button);if(b===button)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
  $('page-title').textContent={neural:'Red neuronal',markets:'Panorama del mercado',model:'Observación del modelo',portfolio:'Cartera verificada',activity:'Registro de actividad'}[activeView];
  $('page-description').textContent={neural:'Entiende el MLP real. Explora una predicción registrada.',markets:'Compara señales. Entiende cada decisión.',model:'Predicciones registradas antes de su resultado. Política: no operar.',portfolio:'Solo datos respaldados por evidencia concordante.',activity:'Actualizaciones, pausas y estado de la fuente.'}[activeView];
}));
$('search').addEventListener('input',renderTable);$('decision-filter').addEventListener('change',renderTable);$('sort-score').addEventListener('click',()=>{descending=!descending;renderTable();});
document.querySelectorAll('[data-period]').forEach(button=>button.addEventListener('click',()=>{period=button.dataset.period;document.querySelectorAll('[data-period]').forEach(b=>b.classList.toggle('active',b===button));drawChart();}));
for(const action of ['start','pause'])$(action).addEventListener('click',async()=>{
  $('start').disabled=true;$('pause').disabled=true;$('action-message').textContent='';
  try{await api('/api/analysis/'+action,'POST');await poll();}catch(error){$('action-message').textContent=error.message;await poll();}
});
$('login-form').addEventListener('submit',async event=>{
  event.preventDefault();const button=event.target.querySelector('button');button.disabled=true;$('login-error').textContent='';
  try{const result=await api('/api/session/login','POST',{password:$('password').value});$('password').value='';csrf=result.csrf;await poll();}catch(error){$('login-error').textContent=error.message;}finally{button.disabled=false;}
});
$('logout').addEventListener('click',async()=>{try{await api('/api/session/logout','POST');showLogin();}catch(error){$('action-message').textContent=error.message;}});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
setInterval(()=>{if(csrf&&!document.hidden&&!state?.neural_explorer)poll();},5000);setInterval(renderFreshness,1000);
setInterval(async()=>{if(csrf&&!document.hidden&&state?.neural_explorer){try{await api('/api/session');connected=true;$('network-banner').hidden=true;$('api-status').textContent='Servidor del panel conectado';}catch{if(csrf){connected=false;$('network-banner').hidden=false;$('api-status').textContent='Sin conexión al panel';}}}},60000);
(async()=>{try{const result=await api('/api/session');csrf=result.csrf;await poll();}catch{showLogin();}})();

/* Estimated probabilities, never the unchanged daily rule score. */
const modelStatusLabels={ready:'Barra disponible',reference:'SPY: referencia, sin clasificador propio',not_eligible:'Sin cobertura suficiente en entrenamiento',insufficient_consecutive_bars:'Faltan 21 barras consecutivas o SPY',outside_session_horizon:'Horizonte fuera de sesión',stale_or_late_bar:'Barra antigua o plazo vencido',awaiting_closed_bars:'Esperando barras cerradas'};
function observation(){return state?.model_observation||null;}
function modelRow(symbol){return observation()?.rows.find(r=>r.symbol===symbol)||null;}
function serverNow(){return serverTime+performance.now()-serverReceived;}
function predictionFresh(p){return Boolean(p&&!p.stale&&connected&&state?.refresh.enabled&&!state.error&&!observation()?.metadata.last_error&&serverNow()<new Date(p.valid_until).getTime());}
function probability(value){return metric(value,'%',100);}
function outcomeText(o){return !o||o.status==='pending'?'Pendiente':o.status==='missing'?'Ausente':o.late?'Evaluado tardío':'Evaluado';}
function renderModelDetail(){
  const m=observation();$('model-detail').hidden=!m;if(!m)return;
  const r=modelRow(selected),p=r?.prediction;
  $('selected-p-up').textContent=p?probability(p.p_up_5m):'—';$('selected-p-net').textContent=p?probability(p.p_net):'—';
  $('selected-model-status').textContent=p?(predictionFresh(p)?'Predicción reciente':'Predicción caducada o actualización pausada')+' · '+outcomeText(p.outcome):(modelStatusLabels[r?.status]||'Sin predicción registrada');
  $('selected-model-status').className='section-note '+(p&&predictionFresh(p)?'model-fresh':'model-stale');
  $('selected-model-time').textContent=p?'Emitida: '+date(p.issued_at)+' · Caduca: '+date(p.valid_until)+' · '+m.model_version:m.model_version+' · Alpaca IEX · política: no operar';
}
function renderModelFreshness(){
  if(!observation())return;
  renderModelDetail();
  document.querySelectorAll('[data-prediction-symbol]').forEach(node=>{const p=modelRow(node.dataset.predictionSymbol)?.prediction;node.textContent=p?(predictionFresh(p)?'Reciente':'Caducada / pausada'):'Sin predicción';node.className=p&&predictionFresh(p)?'model-fresh':'model-stale';});
}
function renderModel(){
  renderProtocol();
  const m=observation();$('model-nav').hidden=!m;
  if(!m){$('model-detail').hidden=true;if(activeView==='model')document.querySelector('[data-view="markets"]').click();return;}
  const meta=m.metadata,summary=m.summary;
  $('model-identity').textContent=(m.mode==='software_test_fixture'?'PRUEBA DE SOFTWARE - ':'')+m.model_family.toUpperCase()+' · '+m.model_version+' · artefacto '+m.model_sha256.slice(0,12)+' · horizonte de cinco minutos';
  $('model-identity').title=m.model_sha256;
  const http=meta.last_request_status===null?'sin respuesta':'HTTP '+meta.last_request_status;
  $('model-connection').textContent=(state.refresh.enabled?'Observación activa':'Observación pausada')+' · '+(meta.market.is_open?'Sesión XNYS abierta':'Fuera de sesión XNYS')+' · última recepción: '+date(meta.last_received_at)+' · '+http+' · latencia GET: '+metric(meta.last_latency_ms,' ms')+' · diferencia de reloj: '+metric(meta.clock_offset_seconds,' s')+(meta.last_error?' · error: '+meta.last_error:'');
  $('model-connection').className='section-note '+(meta.last_error?'model-error':'');
  for(const field of ['registered','pending','evaluated','missing'])$('model-'+field).textContent=summary.loaded?summary[field]:'—';
  const c=m.costs;
  $('model-costs').textContent='Costos supuestos: spread completo '+c.spread_bps+' pb; deslizamiento '+c.slippage_bps_per_side+' pb por lado; tarifa '+c.fee_bps_per_side+' pb por lado. Son estimaciones, no cotizaciones ejecutables. No operar; sin órdenes ni rentabilidad demostrada.';
  const up=summary.scores.up_5m,net=summary.scores.net_positive;
  $('model-score-summary').textContent=up?.samples?up.samples+' resultados observados · Brier subida 5m '+Number(up.brier).toFixed(6)+' · Brier neto positivo '+Number(net.brier).toFixed(6)+'. Muestras solapadas; no prueba rentabilidad.':'Resultados pendientes o ausentes: todavía no hay métricas prospectivas observadas.';
  $('refresh-hint').textContent=m.cadence+'. Pausar detiene nuevas consultas, no modifica la cartera.';
  $('stat-market-note').textContent='Calendario XNYS; reloj local contrastado con HTTP Date';
  const body=document.createDocumentFragment();
  for(const row of m.rows){
    const tr=element('tr'),p=row.prediction;
    tr.append(element('td','',row.symbol),element('td','prob-value',p?probability(p.p_up_5m):'—'),element('td','prob-value',p?probability(p.p_net):'—'));
    const status=element('td');
    if(p){const label=element('span');label.dataset.predictionSymbol=row.symbol;status.append(label,element('small','',date(p.issued_at)));}
    else status.append(element('small','',modelStatusLabels[row.status]||'Sin predicción registrada'));
    const expires=element('td','',p?date(p.valid_until):'—');if(p)expires.append(element('small','','Disponible: '+date(p.input_available_at)));
    tr.append(status,expires,element('td','',p?outcomeText(p.outcome):'—'));body.append(tr);
  }$('model-rows').replaceChildren(body);
  const outcomes=document.createDocumentFragment();
  for(const item of m.recent_outcomes){
    const p=item.prediction,o=item.outcome,tr=element('tr');
    tr.append(element('td','',p.symbol),element('td','',date(p.signal_time)),element('td','',date(o.observed_at)),element('td','',o.status==='evaluated'?(o.up_5m?'Sí':'No / retorno cero'):'—'),element('td','',o.status==='evaluated'?metric(o.net_return,'%',100):'—'),element('td','',outcomeText(o)));outcomes.append(tr);
  }
  if(!m.recent_outcomes.length){const tr=element('tr'),td=element('td','','Aún no hay resultados maduros. No se infieren aciertos ni retornos.');td.colSpan=6;tr.append(td);outcomes.append(tr);}
  $('model-outcomes').replaceChildren(outcomes);renderModelFreshness();
}
function renderProtocol(){
  const p=state?.prospective_protocol;
  $('protocol-card').hidden=!p;if(!p)return;
  $('protocol-progress').textContent=p.closed_sessions+' / '+p.total_sessions+' sesiones cerradas; '+p.published_sessions+' con informe; '+p.qualified_sessions+' cumplen calidad. '+(p.activated?'Protocolo activado manualmente.':'Registrado, sin activar.');
  $('protocol-status').textContent=(p.generating?'Generando corte offline. ':'')+(p.last_error?'Informe pendiente por error: '+p.last_error+'. ':'')+'Corte: '+date(p.last_report_cut)+'. '+p.conclusion+'. Ventana fija, sin extensión.';
  const labels={esperando_corte:'Esperando corte tras cierre',programada:'Programada',en_curso:'En curso',informe_pendiente:'Informe pendiente',sin_observacion:'Sin observación',suficiente_descriptiva:'Cumple calidad descriptiva',cobertura_o_calidad_insuficiente:'Cobertura/calidad insuficiente'};
  const fragment=document.createDocumentFragment();
  p.sessions.forEach(r=>{
    const tr=element('tr');
    [r.session,labels[r.status]||r.status,...['registered','evaluated','pending','missing','invalid','late_resolutions'].map(k=>r[k]==null?'—':String(r[k])),r.coverage==null?'—':(100*r.coverage).toFixed(1)+'%'].forEach(text=>tr.append(element('td','',text)));
    fragment.append(tr);
  });
  $('protocol-sessions').replaceChildren(fragment);
}
