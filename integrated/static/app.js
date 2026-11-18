'use strict';
const $=id=>document.getElementById(id);
let csrf=null,current=null,busy=false,timer=null,spyChallenge=null;
let chartSymbol='SPY',chartRange='252',chartBars=[],chartRequest=0,chartLoaded=false;
const fmt=v=>v==null?'—':typeof v==='object'?JSON.stringify(v):String(v);
const date=v=>v?new Intl.DateTimeFormat('es-MX',{dateStyle:'short',timeStyle:'medium',timeZone:'America/Mexico_City'}).format(new Date(v)):'—';
const probability=v=>typeof v==='number'?(100*v).toFixed(2)+'%':'—';
function node(tag,text,cls=''){const e=document.createElement(tag);e.textContent=text;e.className=cls;return e;}
function table(id,rows){$(id).replaceChildren(...rows.map(values=>{const tr=document.createElement('tr');for(const v of values)tr.append(node('td',fmt(v)));return tr;}));}
function definition(id,rows){$(id).replaceChildren(...rows.flatMap(([a,b])=>[node('dt',a),node('dd',fmt(b))]));}
function setTheme(theme){
 theme=theme==='light'?'light':'dark';document.documentElement.dataset.theme=theme;
 $('theme-toggle').textContent=theme==='dark'?'Modo claro':'Modo oscuro';
 $('theme-toggle').setAttribute('aria-label',theme==='dark'?'Cambiar a modo claro':'Cambiar a modo oscuro');
 try{globalThis.localStorage?.setItem('paper-theme',theme);}catch{}
}
let savedTheme='dark';try{savedTheme=globalThis.localStorage?.getItem('paper-theme')||'dark';}catch{}setTheme(savedTheme);
$('theme-toggle').addEventListener('click',()=>setTheme(document.documentElement.dataset.theme==='dark'?'light':'dark'));
function normalizedBars(rows){
 const unique=new Map();for(const r of rows||[]){const raw=r.date??r.t,close=Number(r.close??r.c);
  if(raw==null||typeof raw==='boolean'||typeof (r.close??r.c)==='boolean'||!Number.isFinite(close)||close<=0)continue;
  const t=typeof raw==='number'?new Date(raw<1e12?raw*1000:raw):new Date(raw);
  if(Number.isFinite(t.getTime()))unique.set(t.toISOString().slice(0,10),{date:t.toISOString().slice(0,10),close});
 }return [...unique.values()].sort((a,b)=>a.date.localeCompare(b.date));
}
const dollars=v=>new Intl.NumberFormat('es-MX',{style:'currency',currency:'USD',maximumFractionDigits:2}).format(v);
function svgNode(tag,attrs={},text){const e=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(text!=null)e.textContent=text;return e;}
function chartPrediction(){const observed=current?.observation?.model_observation||current?.archive?.model_observation;
 const p=observed?.rows?.find(r=>r.symbol===chartSymbol)?.prediction;
 $('chart-up').textContent=chartSymbol==='SPY'?'Referencia':p&&!p.stale?probability(p.p_up_5m):'—';
 $('chart-net').textContent=chartSymbol==='SPY'?'Referencia':p&&!p.stale?probability(p.p_net):'—';
}
function drawChart(){
 const rows=chartRange==='all'?chartBars:chartBars.slice(-Number(chartRange));
 const box=$('price-chart');box.replaceChildren();$('chart-title').textContent=chartSymbol;
 for(const button of document.querySelectorAll('[data-range]'))button.classList.toggle('selected',button.dataset.range===chartRange);
 $('chart-close').textContent=rows.length?dollars(rows.at(-1).close):'—';chartPrediction();
 if(rows.length<2){box.append(node('p',rows.length?'Hace falta otro cierre para dibujar el histórico.':'Histórico no disponible en la caché.','chart-empty'));box.setAttribute('aria-label','Sin suficientes cierres para dibujar el histórico');return;}
 const w=420,h=235,left=4,right=48,top=12,bottom=27;
 const lo=Math.min(...rows.map(r=>r.close)),hi=Math.max(...rows.map(r=>r.close)),pad=Math.max((hi-lo)*.1,hi*.002);
 const min=lo-pad,max=hi+pad,x=i=>left+i*(w-left-right)/(rows.length-1),y=v=>top+(max-v)*(h-top-bottom)/(max-min);
 const svg=svgNode('svg',{viewBox:`0 0 ${w} ${h}`,role:'presentation'});
 for(let i=0;i<4;i++){const v=min+(max-min)*i/3,yy=y(v);svg.append(svgNode('line',{x1:left,y1:yy,x2:w-right,y2:yy,class:'chart-grid'}),svgNode('text',{x:w-right+8,y:yy+3,class:'chart-axis'},v.toFixed(2)));}
 const line=rows.map((r,i)=>(i?'L':'M')+x(i).toFixed(2)+' '+y(r.close).toFixed(2)).join(' ');
 svg.append(svgNode('path',{d:line+` L ${x(rows.length-1)} ${h-bottom} L ${left} ${h-bottom} Z`,class:'chart-area'}),svgNode('path',{d:line,class:'chart-line'}));
 svg.append(svgNode('text',{x:left,y:h-4,class:'chart-axis'},rows[0].date),svgNode('text',{x:w-right,y:h-4,'text-anchor':'end',class:'chart-axis'},rows.at(-1).date));
 box.append(svg);box.setAttribute('aria-label',`${chartSymbol}: ${rows.length} cierres guardados desde ${rows[0].date} hasta ${rows.at(-1).date}. Último cierre ${dollars(rows.at(-1).close)}.`);
 $('chart-state').textContent=`${rows.length} cierres diarios · hasta ${rows.at(-1).date}`;
}
async function selectChartSymbol(symbol){
 if(!csrf)return;chartSymbol=symbol;chartBars=[];chartLoaded=true;const request=++chartRequest;
 $('chart-symbol').value=symbol;$('chart-state').textContent='Consultando histórico guardado…';drawChart();renderMarket();
 try{const result=await api('/api/history/'+encodeURIComponent(symbol));if(request!==chartRequest||!csrf)return;
  chartBars=normalizedBars(result.bars);drawChart();if(chartBars.length<2)$('chart-state').textContent=result.reason||'La caché no contiene suficientes cierres.';
  $('chart-provenance').textContent='Fuente: caché del servidor. '+(result.reason||'Se conserva la fecha de cada cierre. No es una cotización ejecutable.');
 }catch(error){if(request===chartRequest){$('chart-state').textContent=error.message;$('chart-provenance').textContent='No se dibuja una serie estimada.';}}
}
function renderMarket(){
 const observed=current?.observation?.model_observation||current?.archive?.model_observation;
 const rows=observed?.rows||[],query=($('market-search').value||'').trim().toUpperCase(),filter=$('market-filter').value||'all';
 const shown=rows.filter(r=>r.symbol.includes(query)&&(filter!=='reference'||r.symbol==='SPY')&&(filter!=='predictions'||r.prediction&&!r.prediction.stale));
 const trs=shown.map(r=>{const tr=document.createElement('tr');tr.classList.toggle('selected',r.symbol===chartSymbol);const td=document.createElement('td'),button=node('button',r.symbol,'ticker-button');button.addEventListener('click',()=>selectChartSymbol(r.symbol));td.append(button);tr.append(td);
  for(const v of [probability(r.prediction?.p_up_5m),probability(r.prediction?.p_net),date(r.prediction?.issued_at),r.symbol==='SPY'?'Referencia':r.prediction?.stale?'Caducado':r.status])tr.append(node('td',fmt(v)));return tr;});
 if(!trs.length){const tr=document.createElement('tr'),td=node('td',rows.length?'Sin coincidencias.':'Inicia observación para recibir datos.');td.setAttribute('colspan','5');tr.append(td);trs.push(tr);}
 $('market-rows').replaceChildren(...trs);$('market-count').textContent=`${shown.length} de ${rows.length} activos`;
 const symbols=rows.length?rows.map(r=>r.symbol):['SPY'];if(!symbols.includes(chartSymbol))symbols.unshift(chartSymbol);
 if($('chart-symbol').options.length!==symbols.length){$('chart-symbol').replaceChildren(...symbols.map(s=>new Option(s,s)));$('chart-symbol').value=chartSymbol;}
 chartPrediction();
}
$('market-search').addEventListener('input',renderMarket);$('market-filter').addEventListener('change',renderMarket);
$('chart-symbol').addEventListener('change',()=>selectChartSymbol($('chart-symbol').value));
for(const button of document.querySelectorAll('[data-range]'))button.addEventListener('click',()=>{chartRange=button.dataset.range;drawChart();});
async function api(path,method='GET',data){const r=await fetch(path,{method,credentials:'same-origin',cache:'no-store',headers:{...(data?{'Content-Type':'application/json'}:{}),...(csrf?{'X-CSRF-Token':csrf}: {})},body:data?JSON.stringify(data):undefined});const b=await r.json();if(r.status===401){showLogin();throw new Error(b.error||'Inicia sesión');}if(!r.ok){const e=new Error(b.error||'Acción no disponible');e.body=b;throw e;}return b;}
function showLogin(){spyChallenge=null;$('spy-form').hidden=true;$('spy-info').textContent='';$('spy-phrase').value='';csrf=null;current=null;chartRequest++;chartLoaded=false;chartBars=[];$('price-chart').replaceChildren();$('app').hidden=true;$('login').hidden=false;clearTimeout(timer);$('neural-frame').removeAttribute('src');$('neural-frame').hidden=true;}
function view(name){for(const el of document.querySelectorAll('.view'))el.hidden=el.id!=='view-'+name;for(const b of document.querySelectorAll('[data-view]'))b.classList.toggle('selected',b.dataset.view===name);$('page-title').textContent=({market:'Panorama del mercado',model:'Modelo',neural:'Red neuronal',history:'Históricos',portfolio:'Cartera',activity:'Actividad',status:'Estado'})[name];}
function render(s){current=s;const o=s.operations,p=s.profile,observed=s.observation?.model_observation||s.archive?.model_observation;
 if(s.environment==='software_test_fixture'){$('page-note').textContent='SIMULACIÓN OFFLINE · broker y observación sintéticos identificados. Sin red externa.';}
 $('operation-badge').textContent=o.entries_enabled?'SESIÓN PAPER HABILITADA':o.running?'ENTRADAS PAUSADAS':'OPERACIONES APAGADAS';$('operation-badge').classList.toggle('on',o.entries_enabled);
 const policy=s.policy||{authorized:false,reason:'Pendiente de comprobar'};
 const trial=policy.mode==='experimental_paper';
 $('spy-title').textContent=trial?'SPY · referencia de mercado':'SPY heredada · revisión PAPER';
 $('spy-description').textContent=trial?'SPY aporta datos al cálculo de los otros activos. No se compra ni se vende. El lote heredado conserva su riesgo, no recibe protección de esta candidata y sigue contando en la cartera.':'Consulta el lote y las órdenes por GET. Una venta requiere revisión y confirmación explícita.';
 $('start-warning').textContent=trial?'Ensayo con dinero virtual: estrategia no validada. No se presupone expectativa positiva. SPY solo como referencia; su lote heredado permanece sin gestionar.':'Política sujeta a validación independiente de la estrategia.';
 if(trial){spyChallenge=null;$('spy-form').hidden=true;}
 const blockers=(s.preflight||[]).filter(c=>!c.ok).map(c=>c.name+': '+fmt(c.detail));
 $('controls-note').textContent=`Perfil ${p.version} · USD 10 · diez posiciones · disparador 2%. `+(s.can_start?'Requisitos cumplidos; se repiten al activar.':blockers.length?blockers.join(' | '):'Pulsa Comprobar requisitos.');
 $('policy-state').textContent=policy.authorized?(trial?'ENSAYO PAPER · SIN VALIDAR':'EXPERIMENTAL AUTORIZADA'):'NO OPERAR';
 $('policy-note').textContent=policy.reason;$('model-policy-state').textContent=(policy.version||p.execution_policy)+' · '+policy.reason;
 for(const b of document.querySelectorAll('[data-action]'))if(b.dataset.action==='start'){b.disabled=busy||!s.can_start||o.entries_enabled;b.textContent=o.entries_enabled?'Sesión PAPER activa':s.can_start?'Iniciar operaciones PAPER':'Inicio bloqueado · revisar requisitos';b.title=blockers.join(' | ')||'Comprobar requisitos antes de iniciar';}
 $('source').textContent=s.observation?(observed?.enabled?'Observación activa':'Observación pausada'):s.archive?'Captura verificada':'Sin fuente disponible';$('received').textContent=date(observed?.metadata?.last_received_at||(!s.observation && s.archive?.neural_explorer?.capture?.cut));
 table('outcomes',(observed?.recent_outcomes||[]).map(({prediction,outcome})=>[prediction.symbol,outcome.status,date(outcome.observed_at),outcome.net_return==null?'—':(100*outcome.net_return).toFixed(3)+' % (proxy)']));const rows=observed?.rows||[];$('coverage').textContent=rows.filter(r=>r.prediction).length+' / '+rows.length+' con pronóstico';
 renderMarket();if(!chartLoaded&&csrf)void selectChartSymbol(chartSymbol);
 definition('model-info',[['Modelo de señales','MLP congelado'],['Modelo de reanálisis',s.learning.active_model||'Congelado'],['SHA256',observed?.model_sha256||s.neural_explorer?.model?.model_sha256],['Política del protocolo original','1.01 · NO OPERAR; separada del ensayo'],['Horizonte','5 minutos'],['Calibración','Platt · validación temporal separada'],['Seguimiento','REST · barras cerradas por minuto']]);
 $('learning-state').textContent='Estado del flujo: '+s.learning.state+'. No hay entrenamiento recurrente ni promoción automática.';
 if(rows.length && $('symbol').options.length!==rows.length)$('symbol').replaceChildren();if(!$('symbol').options.length){for(const r of rows)$('symbol').append(new Option(r.symbol,r.symbol));if(!rows.length)$('symbol').append(new Option('AAPL','AAPL'));}
 const f=s.finance;$('cash').textContent=f?'USD '+f.cash:'—';const positions=Object.entries(f?.positions||{}).filter(([,v])=>Number(v.qty)>0);const slots=new Set(positions.map(([s])=>s));for(const o of f?.orders||[])if(o.side==='buy'&&!['filled','canceled','rejected','expired'].includes(o.status))slots.add(o.symbol);$('positions').textContent=slots.size+' / 10';table('portfolio-rows',positions.map(([symbol,v])=>[symbol,v.qty,v.cost,v.realized]));
 $('portfolio-note').textContent=f?((f.notice||'Contabilidad confirmada por FILL.')+' '+(trial?f.reference_inventory?.notice||'SPY solo referencia.':'')):'Sin lectura contable actual. Pulsa Comprobar requisitos para consultar el libro.';
 $('protection-issues').replaceChildren(...(f?.protection_issues||[]).map(x=>node('li',x,'fail')),...(f?.exit_actions||[]).map(x=>node('li','Salida '+x.reason+' · '+x.state+' · '+x.identity,x.state==='observed'?'pass':'fail')));
 const labels={budget:'Presupuesto',per_entry_usd:'Máximo por entrada USD',max_positions:'Máximo de posiciones',stop_trigger_fraction:'Disparador de pérdida',take_profit_fraction:'Take-profit',daily_cutoff:'Corte diario',margin:'Margen',new_spy_purchases:'Nuevas compras SPY',protection:'Protección exigida',max_holding_minutes:'Salida por tiempo (minutos)',deteriorated_observations:'Observaciones de deterioro',execution_policy:'Política de ejecución',probability_net_min:'Probabilidad neta mínima del ensayo',minimum_net_expectation_bps:'Expectativa neta mínima (pb)',monitor_seconds:'Seguimiento REST (segundos)',fractional_protection_verified:'Fracciones con protección verificadas'};
 definition('profile',Object.entries(labels).map(([key,label])=>[label,p[key]===null?'Desactivado':p[key]===false?'No':p[key]]));
 $('checks').replaceChildren(...(s.preflight.length?s.preflight:[{name:'Pendiente',ok:false,detail:'Pulsa Comprobar requisitos; no habilita operaciones.'}]).map(c=>node('li',(c.ok?'✓ ':'○ ')+c.name+' · '+fmt(c.detail),c.ok?'pass':'fail')));
 $('system-error').textContent=o.last_error||'';
 $('events').replaceChildren(...s.activity.map(e=>{const a=document.createElement('article');a.append(node('time',date(e.at)),node('p',e.kind+' · '+fmt(e.detail)));return a;}));
 $('updated').textContent='Último ciclo: '+date(s.last_cycle);$('connection').textContent='Panel conectado';
}
async function refresh(){try{render(await api('/api/state'));}catch(e){$('connection').textContent='Sin conexión · revisa servidor';}finally{if(csrf)timer=setTimeout(refresh,10000);}}
async function enter(){const s=await api('/api/session');csrf=s.csrf;$('login').hidden=true;$('app').hidden=false;clearTimeout(timer);await refresh();}
$('login-form').addEventListener('submit',async e=>{e.preventDefault();try{const s=await api('/api/session/login','POST',{password:$('password').value});$('password').value='';csrf=s.csrf;await enter();}catch(error){$('login-error').textContent=error.message;}});
$('logout').addEventListener('click',async()=>{try{await api('/api/session/logout','POST',{});showLogin();}catch(e){$('action-result').textContent=e.message;}});
for(const b of document.querySelectorAll('[data-view]'))b.addEventListener('click',()=>view(b.dataset.view));
async function control(action){if(busy)return;busy=true;const buttons=[...document.querySelectorAll('[data-action]')];buttons.forEach(x=>x.disabled=true);$('action-result').textContent='Comprobando y registrando…';try{const result=await api('/api/control','POST',{action,id:crypto.randomUUID()});const detail={start:'Sesión habilitada; el motor evaluará cada señal.',pause:result.management?'Entradas pausadas; salidas propias activas.':'Compras apagadas; la gestión de salidas está detenida.',observe:'Observación iniciada.',pause_observation:'Observación y compras pausadas.',preflight:'Consulta el detalle en Estado.',stop:'Gestión local detenida. Posiciones y órdenes pendientes permanecen en Alpaca; stops DAY vencen al cierre.',manage:'Solo gestión de salidas propias activa; compras apagadas; SPY excluida.'};$('action-result').textContent=result.ok?'Control registrado. '+(detail[action]||''):(result.error||'Bloqueado');}catch(e){$('action-result').textContent=e.message;if(e.body?.checks&&current)current.preflight=e.body.checks;}finally{busy=false;buttons.forEach(x=>x.disabled=false);clearTimeout(timer);if(csrf)await refresh();}}
for(const b of document.querySelectorAll('[data-action]'))b.addEventListener('click',()=>{if(busy||b.disabled)return;if(b.dataset.action==='start'){$('start-profile').textContent='Perfil '+current.profile.version+' · '+current.policy?.version;$('start-dialog').showModal();return;}return control(b.dataset.action);});
$('cancel-start').addEventListener('click',()=>$('start-dialog').close());
$('confirm-start').addEventListener('click',()=>{$('start-dialog').close();return control('start');});
$('open-neural').addEventListener('click',()=>{$('neural-frame').src='/neural/';$('neural-frame').hidden=false;});
$('history-form').addEventListener('submit',async e=>{e.preventDefault();try{const data=await api('/api/history/'+encodeURIComponent($('symbol').value));table('history-rows',(data.bars||[]).slice(-100).reverse().map(r=>[r.date||r.t,r.close??r.c]));$('history-note').textContent=data.reason||'Consulta de caché local. Fechas y procedencia conservadas; sin nuevas descargas por interacción.';}catch(error){$('history-note').textContent=error.message;}});
const spyForm=$('spy-form'),spyText=$('spy-phrase');
$('review-spy').addEventListener('click',async()=>{
 if(busy)return;busy=true;spyChallenge=null;spyForm.hidden=true;spyText.value='';$('confirm-spy').disabled=true;
 $('spy-info').textContent='Conciliando la cuenta, órdenes y movimientos por GET…';
 try{const result=await api('/api/legacy-spy','POST',{action:'review'}),p=result.preview;
 $('spy-info').textContent=`Cuenta …${p.account_suffix} · ${date(p.checked_at)}. SPY: ${p.qty}; disponible: ${p.available}. Costo USD ${p.cost}; bid/ask ${p.bid}/${p.ask} (${date(p.quote_at)}). Órdenes pendientes: ${fmt(p.orders)}. FILL de SPY: ${p.fills}. ${current?.policy?.mode==='experimental_paper'?'SPY solo referencia; sin venta autorizada.':`Venta estimada USD ${p.estimated_proceeds}; resultado estimado USD ${p.estimated_pnl} antes de cargos. Estado de venta: ${p.prior_status||'sin intento'}.`} ${p.reasons.join('; ')}`;
 if(result.challenge){spyChallenge=result;$('spy-instruction').textContent='Venta market DAY sin precio garantizado. Los FILL actualizarán la candidata; el libro original requerirá conciliación aparte. Para aceptar esta venta y su registro escribe: '+result.phrase;spyForm.hidden=false;}
 }catch(error){$('spy-info').textContent=error.message;}finally{busy=false;}
});
spyText.addEventListener('input',()=>{$('confirm-spy').disabled=!spyChallenge||spyText.value!==spyChallenge.phrase;});
spyForm.addEventListener('submit',async event=>{event.preventDefault();if(busy||!spyChallenge||spyText.value!==spyChallenge.phrase)return;
 busy=true;const ticket=spyChallenge;spyChallenge=null;spyForm.hidden=true;
 try{const r=await api('/api/legacy-spy','POST',{action:'confirm',challenge:ticket.challenge,confirmation:spyText.value});$('spy-info').textContent=`Orden ${r.identity}: ${r.status}; cantidad ejecutada confirmada: ${r.filled_qty}. Revisar SPY por GET para consultar de nuevo.`;}
 catch(error){$('spy-info').textContent=error.message+' · Revisa por GET; no repitas el envío.';}finally{busy=false;spyText.value='';}
});
enter().catch(()=>showLogin());
