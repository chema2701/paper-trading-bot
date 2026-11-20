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
 globalThis.PaperBrain?.refreshTheme();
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
 $('chart-signal-time').textContent=chartSymbol==='SPY'?'SPY: referencia, sin clasificador propio.':p?'Señal guardada: '+date(p.issued_at)+(p.stale?' · caducada':''):'Sin pronóstico registrado para este activo.';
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
function showLogin(){globalThis.PaperOkx?.clear();globalThis.PaperMexc?.clear();spyChallenge=null;$('spy-form').hidden=true;$('spy-info').textContent='';$('spy-phrase').value='';csrf=null;current=null;chartRequest++;chartLoaded=false;chartBars=[];$('price-chart').replaceChildren();$('app').hidden=true;$('login').hidden=false;clearTimeout(timer);$('neural-frame').removeAttribute('src');$('neural-frame').hidden=true;globalThis.PaperBrain?.clear();globalThis.PaperWorkspace?.clear();globalThis.PaperMexc?.clear();}
function view(name){for(const el of document.querySelectorAll('.view'))el.hidden=el.id!=='view-'+name;for(const b of document.querySelectorAll('[data-view]'))b.classList.toggle('selected',b.dataset.view===name);$('page-title').textContent=({market:'Centro de operaciones MEXC',model:'Modelo y aprendizaje',neural:'Cerebro',history:'Históricos',portfolio:'Cartera (antecedente Alpaca/SPY)',activity:'Actividad',status:'Estado'})[name];document.querySelector('.controls.card').hidden=true;$('operation-badge').hidden=true;$('page-note').hidden=true;globalThis.PaperBrain?.setVisible(name==='neural');globalThis.PaperWorkspace?.setView(name);globalThis.PaperMexc?.setView(name);globalThis.PaperOkx?.setView(name);}
function render(s){current=s;const o=s.operations,p=s.profile,observed=s.observation?.model_observation||s.archive?.model_observation;
 if(s.environment==='software_test_fixture'){$('page-note').textContent='SIMULACIÓN OFFLINE · broker y observación sintéticos identificados. Sin red externa.';}
 $('operation-badge').textContent=o.locked?'ALPACA · SOLO CONSULTA':o.entries_enabled?'SESIÓN PAPER HABILITADA':o.running?'ENTRADAS PAUSADAS':'OPERACIONES APAGADAS';$('operation-badge').classList.toggle('on',o.entries_enabled);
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
 for(const b of document.querySelectorAll('[data-action]'))if(b.dataset.action==='start'){b.disabled=busy||!s.can_start||o.entries_enabled||!!o.locked;b.textContent=o.locked?'Alpaca en modo consulta':o.entries_enabled?'Sesión PAPER activa':s.can_start?'Iniciar operaciones PAPER':'Inicio bloqueado · revisar requisitos';b.title=o.locked||blockers.join(' | ')||'Comprobar requisitos antes de iniciar';}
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
 globalThis.PaperBrain?.update(s);globalThis.PaperWorkspace?.update(s);
}
async function refresh(){try{render(await api('/api/state'));}catch(e){$('connection').textContent='Sin conexión · revisa servidor';}finally{if(csrf)timer=setTimeout(refresh,10000);}}
async function enter(){const s=await api('/api/session');csrf=s.csrf;$('login').hidden=true;$('app').hidden=false;clearTimeout(timer);await refresh();globalThis.PaperMexc?.setView('market');globalThis.PaperOkx?.setView('market');}
$('login-form').addEventListener('submit',async e=>{e.preventDefault();try{const s=await api('/api/session/login','POST',{password:$('password').value});$('password').value='';csrf=s.csrf;await enter();}catch(error){$('login-error').textContent=error.message;}});
$('logout').addEventListener('click',async()=>{try{await api('/api/session/logout','POST',{});showLogin();}catch(e){$('action-result').textContent=e.message;}});
for(const b of document.querySelectorAll('[data-view]'))b.addEventListener('click',()=>view(b.dataset.view));
async function control(action){if(busy)return;busy=true;const buttons=[...document.querySelectorAll('[data-action]')];buttons.forEach(x=>x.disabled=true);$('action-result').textContent='Comprobando y registrando…';try{const result=await api('/api/control','POST',{action,id:crypto.randomUUID()});const detail={start:'Sesión habilitada; el motor evaluará cada señal.',pause:result.management?'Entradas pausadas; salidas propias activas.':'Compras apagadas; la gestión de salidas está detenida.',observe:'Observación iniciada.',pause_observation:'Observación y compras pausadas.',preflight:'Consulta el detalle en Estado.',stop:'Gestión local detenida. Posiciones y órdenes pendientes permanecen en Alpaca; stops DAY vencen al cierre.',manage:'Solo gestión de salidas propias activa; compras apagadas; SPY excluida.'};$('action-result').textContent=result.ok?'Control registrado. '+(detail[action]||''):(result.error||'Bloqueado');}catch(e){$('action-result').textContent=e.message;if(e.body?.checks&&current)current.preflight=e.body.checks;}finally{busy=false;buttons.forEach(x=>x.disabled=false);clearTimeout(timer);if(csrf)await refresh();}}
for(const b of document.querySelectorAll('[data-action]'))b.addEventListener('click',()=>{if(busy||b.disabled)return;if(b.dataset.action==='start'){$('start-profile').textContent='Perfil '+current.profile.version+' · '+current.policy?.version;$('start-dialog').showModal();return;}return control(b.dataset.action);});
$('cancel-start').addEventListener('click',()=>$('start-dialog').close());
$('confirm-start').addEventListener('click',()=>{$('start-dialog').close();return control('start');});
$('open-neural').addEventListener('click',()=>{$('neural-frame').src='/neural/';$('neural-frame').hidden=false;});
$('history-form').addEventListener('submit',async e=>{e.preventDefault();try{const data=await api('/api/history/'+encodeURIComponent($('symbol').value));table('history-rows',(data.bars||[]).slice().reverse().map(r=>[r.date||r.t,r.close??r.c]));$('history-note').textContent=(data.bars?.length||0)+' cierres guardados. '+(data.reason||'Consulta de caché local. Fechas y procedencia conservadas; sin nuevas descargas por interacción.');}catch(error){$('history-note').textContent=error.message;}});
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

// Read-only neural studio. The cortex is illustrative; the graph and values come
// exclusively from the authenticated, verified cache. This code never trains or trades.
const BrainGeometry=Object.freeze({
 cortex(detail=24){
  const points=[],edges=[],ridges=[];
  function hemisphere(side,v,u,lift=0){
   const fold=.052*Math.sin(12*u+2*Math.sin(3*v))*Math.sin(10*v+Math.sin(4*u));
   const cv=Math.cos(v),r=fold+lift;
   return {x:side*(.045+(.64+r)*cv*Math.cos(u)),y:.73*Math.sin(v)+.09*Math.sin(u)*cv+r*.8,
    z:(.91+r)*cv*Math.sin(u)*(1+.10*Math.sin(u))};
  }
  function surface(rows,cols,point,kind,wrap=false){
   const start=points.length;
   for(let r=0;r<=rows;r++)for(let c=0;c<=cols;c++){
    points.push({...point(r/rows,c/cols),kind});const i=points.length-1;
    if(r)edges.push([i-cols-1,i]);if(c)edges.push([i-1,i]);
   }
   return start;
  }
  for(const side of [-1,1]){
   surface(18,detail,(a,b)=>hemisphere(side,-Math.PI/2+.045+a*(Math.PI-.09),-Math.PI/2+b*Math.PI),'cortex');
   // Curving cortical ridges, decorative anatomy rather than invented model connections.
   for(let row=0;row<9;row++){
    const path=[];
    for(let c=0;c<=65;c++){
     const u=-1.48+c*2.96/65,v=-1.14+row*.28+.065*Math.sin(u*8+row*1.8)+.045*Math.sin(u*14-row);
     points.push({...hemisphere(side,v,u,.015),kind:'fold'});path.push(points.length-1);
     if(c)edges.push([path[c-1],path[c]]);
    }ridges.push(path);
   }
  }
  // A distinct striated cerebellum and narrow stem make the silhouette legible in orbit.
  surface(10,18,(a,b)=>{const v=(a-.5)*Math.PI,u=b*2*Math.PI,r=1+.035*Math.cos(a*65);
   return {x:.39*r*Math.cos(v)*Math.cos(u),y:-.58+.27*r*Math.sin(v),z:-.53+.34*Math.cos(v)*Math.sin(u)};
  },'cerebellum');
  surface(9,10,(a,b)=>{const u=b*2*Math.PI,r=.105*(1-.45*a);
   return {x:r*Math.cos(u),y:-.65-.46*a,z:-.25-.13*a+r*Math.sin(u)};
  },'stem');
  return {points,edges,ridges};
 },
 graph(network){
  if(!network?.sizes?.length||!network.layers)return {points:[],edges:[]};
  const points=[],edges=[],offsets=[];
  network.sizes.forEach((count,layer)=>{
   offsets.push(points.length);
   for(let i=0;i<count;i++)points.push({x:-.49+layer*.98/(network.sizes.length-1),
    y:count===1?0:.59-(i/(count-1))*1.18,z:.12*Math.sin(i*2.4+layer),layer,index:i});
  });
  network.layers.forEach((l,layer)=>l.weights.forEach((weights,i)=>weights.forEach((weight,j)=>{
   if(Number.isFinite(weight)&&points[offsets[layer]+i]&&points[offsets[layer+1]+j])
    edges.push({from:offsets[layer]+i,to:offsets[layer+1]+j,weight});
  })));
  return {points,edges};
 },
 project(p,yaw,pitch,zoom,w,h){
  const x=p.x*Math.cos(yaw)+p.z*Math.sin(yaw),z=-p.x*Math.sin(yaw)+p.z*Math.cos(yaw);
  const y=p.y*Math.cos(pitch)-z*Math.sin(pitch),depth=p.y*Math.sin(pitch)+z*Math.cos(pitch);
  const scale=Math.min(w*.38,h*.39)*zoom*3.8/(3.8-depth);
  return {x:w/2+x*scale,y:h*.48-y*scale,depth,scale};
 }
});
globalThis.PaperBrain=(()=>{
 const canvas=$('brain-canvas'),ctx=canvas.getContext?.('2d')||null;
 const reduced=globalThis.matchMedia?.('(prefers-reduced-motion: reduce)');
 const finite=v=>typeof v==='number'&&Number.isFinite(v);
 const number=v=>finite(v)?new Intl.NumberFormat('es-MX',{maximumSignificantDigits:7}).format(v):'—';
 const stamp=v=>v&&Number.isFinite(Date.parse(v))?date(v):'—';
 const statusName=v=>({pending:'Pendiente',evaluated:'Evaluado',missing:'Resultado ausente',absent:'Sin vector',invalid:'Inválido',recent:'Reciente'}[v]||'Registrado');
 const key=s=>s?.prediction?[s.prediction.symbol,s.prediction.signal_time,s.prediction.issued_at].join('|'):'';
 let data=null,source=null,asset='',target='net_positive',recordKey='',selected=0,follow=true,held=null;
 let visible=false,rotating=!reduced?.matches,yaw=.6,pitch=.12,zoom=1,frame=0,last=0,drag=null,screenNodes=[];
 let graph={points:[],edges:[]},mesh=BrainGeometry.cortex(),baseline=null,lastHead=null,wasLive=false,pulseUntil=0,newRecords=0;
 let colors={shell:'#6499c4',wire:'#587294',data:'#67d9ff',model:'#b6a0ff',text:'#e9effa'};
 const allSamples=()=>{
  if(!data)return [];
  const list=[data.samples?.[asset],...(data.alternatives?.[asset]||[])].filter(Boolean);
  if(!follow&&held?.prediction?.symbol===asset&&!list.some(s=>key(s)===key(held)))list.push(held);
  return [...new Map(list.map(s=>[key(s),s])).values()];
 };
 const sample=()=>allSamples().find(s=>key(s)===recordKey)||allSamples()[0]||null;
 const network=()=>data?.model?.networks?.[target]||null;
 function trace(){
  const s=sample(),t=s?.trace?.targets?.[target],n=network(),p=s?.prediction?.[target==='up_5m'?'p_up_5m':'p_net'];
  if(!data?.capture?.verified||!data.capture.authentic||asset==='SPY'||['invalid','absent'].includes(s?.status)||!n||!t?.verified||
   !finite(t.calibrated)||t.calibrated<0||t.calibrated>1||!finite(p)||Math.abs(t.calibrated-p)>1e-12)return null;
  if(s.trace.scaled?.length!==n.sizes[0]||s.trace.original?.length!==n.sizes[0]||
   !s.trace.scaled.every(finite)||!s.trace.original.every(finite)||t.layers?.length!==n.sizes.length-1)return null;
  if(!t.layers.every((l,i)=>l.a?.length===n.sizes[i+1]&&l.z?.length===n.sizes[i+1]&&l.a.every(finite)&&l.z.every(finite)))return null;
  return t;
 }
 function options(id,items,value){$(id).replaceChildren(...items.map(([v,label])=>new Option(label,v)));$(id).value=value;}
 function values(id,items){definition(id,items);}
 function nodeLabel(p){return p.layer===0?(data?.model?.features?.[p.index]?.label||'Entrada '+(p.index+1)):
  p.layer===network().sizes.length-1?'Salida · antes de calibración':`Capa ${p.layer} · neurona ${p.index+1}`;}
 function selectRecords(){
  const list=allSamples();
  if(follow||!list.some(s=>key(s)===recordKey))recordKey=key(list[0]);
  options('brain-record',list.map(s=>[key(s),s.prediction?stamp(s.prediction.issued_at)+' · '+statusName(s.status):'Sin vector guardado']),recordKey);
 }
 function renderDetail(){
  const p=graph.points[selected],s=sample(),t=trace(),n=network(),pred=s?.prediction;
  const stale=s?.stale||(pred?.valid_until&&Date.parse(pred.valid_until)<Date.now());
  $('brain-probability').textContent=t?probability(t.calibrated):'—';
  $('brain-record-state').textContent=asset==='SPY'?'SPY es referencia; no tiene clasificador propio.':
   t?`${target==='up_5m'?'Subida a 5 minutos':'Neto positivo con costos supuestos'} · ${statusName(s.status)}${stale?' · caducado':''}`:
   (s?.reason||'Sin vector registrado y verificado; activaciones desconocidas.');
  $('brain-provenance').textContent='Emitido: '+stamp(pred?.issued_at)+'. '+
   (t?'Valores del recorrido verificado. Recopilar datos no actualiza los pesos.':'No se sustituyen valores desconocidos por cero.');
  values('brain-record-info',[
   ['Barra de la señal',stamp(pred?.signal_time)],['Emisión',stamp(pred?.issued_at)],
   ['Entrada disponible',stamp(pred?.input_available_at)],['Caducidad',stamp(pred?.valid_until)],
   ['Modelo SHA256',data?.model?.model_sha256],['Huella de captura',data?.capture?.journal_head],
   ...(pred?.record_sha256?[['Huella del registro',pred.record_sha256]]:[]),
   ['Resultado observado',s?.outcome?.status==='evaluated'?`Subida: ${s.outcome.up_5m}; neto positivo: ${s.outcome.net_positive}`:'Pendiente o no disponible']]);
  $('brain-weights').replaceChildren();
  if(!p){$('brain-detail-title').textContent='Sin arquitectura disponible';$('brain-detail-description').textContent='Los datos se cargan al autenticarte.';values('brain-values',[]);return;}
  $('brain-detail-title').textContent=nodeLabel(p);
  if(p.layer===0){
   const f=data.model.features[p.index]||{};
   $('brain-detail-description').textContent=(f.explanation||'Variable del contrato original.')+(f.reference?' SPY aporta contexto, no una orden sobre SPY.':'');
   values('brain-values',[['Original',t?number(s.trace.original[p.index]):'—'],['Escalado',t?number(s.trace.scaled[p.index]):'—'],
    ['Unidad',f.unit],['Media del entrenamiento',number(f.mean)],['Escala del entrenamiento',number(f.scale)],['Fórmula',f.formula]]);
  }else{
   const layer=p.layer-1,l=n.layers[layer],output=p.layer===n.sizes.length-1;
   $('brain-detail-description').textContent=output?'Salida logística antes del calibrador independiente. El porcentaje de arriba ya está calibrado.':
    'Unidad matemática de una capa oculta. Sus conexiones no son una explicación causal del mercado.';
   values('brain-values',[['Suma antes de activar',number(t?.layers[layer].z[p.index])],['Activación '+(output?'logística':'ReLU'),number(t?.layers[layer].a[p.index])],
    ['Sesgo',number(l.biases[p.index])],...(output?[['Probabilidad calibrada',t?probability(t.calibrated):'—'],['Calibrador',n.calibration.kind],['Coeficiente',number(n.calibration.coefficient)],['Intercepto',number(n.calibration.intercept)]]:[])]);
   const previous=t?(layer===0?s.trace.scaled:t.layers[layer-1].a):null;
   table('brain-weights',l.weights.map((weights,i)=>[layer===0?(data.model.features[i]?.label||'Entrada '+(i+1)):`Neurona ${i+1}`,
    number(weights[p.index]),number(previous?.[i]),previous?number(previous[i]*weights[p.index]):'—']));
  }
 }
 function renderFeed(){
  const entries=[];for(const [symbol,s] of Object.entries(data?.samples||{}))
   for(const item of [s,...(data.alternatives?.[symbol]||[])])if(item?.prediction)entries.push({symbol,item});
  const unique=[...new Map(entries.map(e=>[key(e.item),e])).values()].sort((a,b)=>
   (Date.parse(b.item.prediction.issued_at)||0)-(Date.parse(a.item.prediction.issued_at)||0));
  const summary=source?.summary||source?.model_observation?.summary;
  $('brain-counts').textContent=summary?`${summary.registered??'—'} registrados · ${summary.evaluated??'—'} evaluados`:
   `${unique.length} vectores disponibles en esta vista`;
  $('brain-feed-note').textContent=(data?.capture?.no_live_updates===false?'Caché de observación · ': 'Captura histórica · ')+
   'Emisión real de cada pronóstico. Esta lista es una selección de la caché; no es el diario completo ni un entrenamiento.';
  $('brain-feed').replaceChildren(...unique.slice(0,6).map(({symbol,item})=>{
   const li=node('li',''),button=node('button','');button.type='button';
   button.append(node('strong',symbol+' · '+stamp(item.prediction.issued_at)),node('span',statusName(item.status)+' · '+(item.stale?'caducado':'ver fecha de validez')));
   button.addEventListener('click',()=>{asset=symbol;recordKey=key(item);follow=false;held=item;$('brain-follow').checked=false;rebuild();});li.append(button);return li;
  }));
 }
 function rebuild(){
  const symbols=Object.keys(data?.samples||{}).sort();
  if(!symbols.includes(asset))asset=symbols.includes('AAPL')?'AAPL':symbols.find(s=>s!=='SPY')||symbols[0]||'';
  options('brain-asset',symbols.map(s=>[s,s]),asset);$('brain-target').value=target;
  selectRecords();graph=BrainGeometry.graph(network());selected=Math.min(selected,Math.max(0,graph.points.length-1));
  options('brain-node',graph.points.map((p,i)=>[String(i),nodeLabel(p)]),String(selected));
  $('brain-architecture').textContent=network()?network().sizes.join(' → ')+' · dos clasificadores independientes':'Arquitectura pendiente';
  renderDetail();renderFeed();draw();
 }
 function update(state){
  const next=state?.neural_explorer||state?.archive?.neural_explorer||null;
  source=state?.observation?.model_observation||state?.archive?.model_observation||null;
  const live=next?.capture?.no_live_updates===false&&next.capture.verified&&next.capture.authentic;
  const keys=new Set(Object.values(next?.samples||{}).filter(s=>s.prediction&&s.trace&&!['invalid','absent'].includes(s.status)&&
   [['up_5m','p_up_5m'],['net_positive','p_net']].every(([t,p])=>s.trace.targets?.[t]?.verified&&
    finite(s.prediction[p])&&finite(s.trace.targets[t].calibrated)&&Math.abs(s.prediction[p]-s.trace.targets[t].calibrated)<=1e-12)).map(key));
  const head=next?.capture?.journal_head;
  newRecords=live&&wasLive&&source?.enabled&&baseline&&head&&head!==lastHead?[...keys].filter(k=>!baseline.has(k)).length:0;
  if(newRecords&&!reduced?.matches)pulseUntil=(globalThis.performance?.now?.()||Date.now())+1400;
  if(!live||!source?.enabled)pulseUntil=0;
  if(data?.model?.model_sha256!==next?.model?.model_sha256||data?.capture?.no_live_updates!==next?.capture?.no_live_updates)held=null;
  baseline=keys;lastHead=head;wasLive=!!live;data=next;
  $('brain-source-state').textContent=live?(source?.enabled?'Observación · caché verificada':'Observación pausada · caché verificada'):
   next?.capture?.available?'Captura histórica'+(next.capture.exploratory?' · exploratoria':''):'Sin captura disponible';
  $('brain-motion-note').textContent='La silueta y el giro son visuales; los nodos interiores representan la red real. '+
   (newRecords?`${newRecords} ${newRecords===1?'nuevo vector guardado detectado':'nuevos vectores guardados detectados'} en esta actualización.`:'Los destellos solo indican nuevos vectores verificados durante la observación.');
  rebuild();wake();
 }
 function refreshTheme(){
  if(globalThis.getComputedStyle){const c=globalThis.getComputedStyle(document.documentElement);
   for(const [key,token] of Object.entries({shell:'--brain-shell',wire:'--brain-wire',data:'--green',model:'--violet',text:'--text'}))colors[key]=c.getPropertyValue(token).trim()||colors[key];}
  draw();
 }
 function draw(now=globalThis.performance?.now?.()||Date.now()){
  if(!ctx||!visible||document.hidden)return;
  const rect=canvas.getBoundingClientRect(),w=rect.width,h=rect.height;if(!w||!h)return;
  const ratio=Math.min(globalThis.devicePixelRatio||1,1.5),width=Math.round(w*ratio),height=Math.round(h*ratio);
  if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}
  ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,w,h);
  const project=p=>BrainGeometry.project(p,yaw,pitch,zoom,w,h),shell=mesh.points.map(project);
  const close=Math.min(1,Math.max(0,(zoom-1)/.85));
  ctx.lineWidth=.65;ctx.strokeStyle=colors.wire;ctx.globalAlpha=.29*(1-.7*close);
  ctx.beginPath();for(const [a,b] of mesh.edges){ctx.moveTo(shell[a].x,shell[a].y);ctx.lineTo(shell[b].x,shell[b].y);}ctx.stroke();
  ctx.fillStyle=colors.shell;ctx.globalAlpha=.65*(1-.6*close);
  for(let i=0;i<shell.length;i++){const p=shell[i];ctx.beginPath();ctx.arc(p.x,p.y,mesh.points[i].kind==='stem'?.65:1,0,Math.PI*2);ctx.fill();}
  ctx.strokeStyle=colors.data;ctx.lineWidth=1.15;ctx.globalAlpha=.48*(1-.85*close);
  for(const ridge of mesh.ridges){ctx.beginPath();ridge.forEach((index,i)=>{const p=shell[index];if(i)ctx.lineTo(p.x,p.y);else ctx.moveTo(p.x,p.y);});ctx.stroke();}
  const nodes=graph.points.map(project);screenNodes=nodes;
  const pulse=Math.max(0,Math.min(1,(pulseUntil-now)/1400)),t=trace(),s=sample(),known=!!t;
  for(const e of graph.edges){const a=nodes[e.from],b=nodes[e.to],focused=e.to===selected||e.from===selected;
   ctx.globalAlpha=focused?.50:Math.min(.15,.025+Math.abs(e.weight)*.05)*(close+.35);
   ctx.strokeStyle=e.weight<0?colors.model:colors.data;ctx.lineWidth=focused?1:.6;
   ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();
  }
  graph.points.forEach((p,i)=>{const a=nodes[i],v=t?(p.layer===0?s.trace.scaled[p.index]:t.layers[p.layer-1].a[p.index]):null,active=finite(v)?Math.min(1,Math.abs(v)/3):0;
   ctx.fillStyle=known?(p.layer===0?colors.data:colors.model):colors.wire;ctx.globalAlpha=.65+active*.35;
   ctx.beginPath();ctx.arc(a.x,a.y,(i===selected?5:2.5+active*1.5)+pulse*2,0,Math.PI*2);ctx.fill();
   if(i===selected){ctx.globalAlpha=.9;ctx.strokeStyle=colors.text;ctx.lineWidth=1.2;ctx.beginPath();ctx.arc(a.x,a.y,8,0,Math.PI*2);ctx.stroke();}
  });
  ctx.globalAlpha=1;
 }
 function loop(now){frame=0;if(!visible||document.hidden)return;
  if(!last||now-last>=32){if(rotating)yaw+=Math.min(64,now-last||32)*.00015;draw(now);last=now;}
  if(rotating||now<pulseUntil)frame=globalThis.requestAnimationFrame?.(loop)||0;
 }
 function wake(){if(!frame&&visible&&!document.hidden)frame=globalThis.requestAnimationFrame?.(loop)||0;}
 function setVisible(value){visible=!!value;last=0;if(!visible){if(frame)globalThis.cancelAnimationFrame?.(frame);frame=0;return;}draw();wake();}
 function clear(){setVisible(false);data=null;source=null;held=null;baseline=null;lastHead=null;wasLive=false;newRecords=0;pulseUntil=0;recordKey='';asset='';graph={points:[],edges:[]};
  for(const id of ['brain-asset','brain-record','brain-node','brain-values','brain-record-info','brain-weights','brain-feed'])$(id).replaceChildren();
  $('brain-probability').textContent='—';$('brain-record-state').textContent='Sin sesión';$('brain-provenance').textContent='';$('brain-source-state').textContent='Sin datos cargados';
  $('brain-detail-title').textContent='Selecciona un nodo';$('brain-detail-description').textContent='';$('brain-counts').textContent='Sin observación';$('brain-architecture').textContent='Arquitectura pendiente';
  ctx?.clearRect(0,0,canvas.width||0,canvas.height||0);screenNodes=[];
 }
 $('brain-asset').addEventListener('change',()=>{asset=$('brain-asset').value;recordKey='';held=null;rebuild();});
 $('brain-target').addEventListener('change',()=>{target=$('brain-target').value==='up_5m'?'up_5m':'net_positive';rebuild();});
 $('brain-record').addEventListener('change',()=>{recordKey=$('brain-record').value;follow=false;held=sample();$('brain-follow').checked=false;renderDetail();draw();});
 $('brain-follow').addEventListener('change',()=>{follow=!!$('brain-follow').checked;if(follow)held=null;else held=sample();rebuild();});
 $('brain-node').addEventListener('change',()=>{selected=Number($('brain-node').value)||0;renderDetail();draw();});
 function setZoom(value){zoom=Math.min(2.2,Math.max(.8,Number(value)||1));$('brain-zoom').value=String(zoom);$('brain-zoom-value').textContent=zoom.toFixed(2)+'×';
  $('brain-level').textContent=zoom>1.6?'Neuronas y conexiones':zoom>1.15?'Variables y activaciones':'Vista del cerebro';draw();}
 $('brain-zoom').addEventListener('input',()=>setZoom($('brain-zoom').value));
 $('brain-rotate').addEventListener('click',()=>{rotating=!rotating;$('brain-rotate').textContent=rotating?'Pausar giro':'Girar cerebro';$('brain-rotate').setAttribute('aria-pressed',String(rotating));wake();});
 canvas.addEventListener('wheel',event=>{if(!visible)return;event.preventDefault();setZoom(zoom-event.deltaY*.001);},{passive:false});
 canvas.addEventListener('pointerdown',event=>{drag={id:event.pointerId,x:event.clientX,y:event.clientY,moved:false};canvas.setPointerCapture?.(event.pointerId);});
 canvas.addEventListener('pointermove',event=>{if(!drag||event.pointerId!==drag.id)return;const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
  if(Math.abs(dx)+Math.abs(dy)>2)drag.moved=true;yaw+=dx*.008;pitch=Math.max(-.9,Math.min(.9,pitch+dy*.005));drag.x=event.clientX;drag.y=event.clientY;draw();});
 canvas.addEventListener('pointerup',event=>{if(!drag||drag.id!==event.pointerId)return;
  if(!drag.moved){const rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=event.clientY-rect.top;
   let best=18,index=-1;screenNodes.forEach((p,i)=>{const d=Math.hypot(p.x-x,p.y-y);if(d<best){best=d;index=i;}});
   if(index>=0){selected=index;$('brain-node').value=String(index);renderDetail();draw();}}
  canvas.releasePointerCapture?.(event.pointerId);drag=null;});
 canvas.addEventListener('pointercancel',()=>{drag=null;});
 document.addEventListener?.('visibilitychange',()=>{if(document.hidden){if(frame)globalThis.cancelAnimationFrame?.(frame);frame=0;}else{draw();wake();}});
 globalThis.addEventListener?.('resize',()=>draw());
 reduced?.addEventListener?.('change',event=>{if(event.matches){rotating=false;pulseUntil=0;$('brain-rotate').textContent='Girar cerebro';draw();}});
 $('brain-rotate').textContent=rotating?'Pausar giro':'Girar cerebro';$('brain-rotate').setAttribute('aria-pressed',String(rotating));
 setZoom(1);refreshTheme();
 return Object.freeze({update,clear,setVisible,refreshTheme});
})();

// Unified read-only monitoring and explicitly confirmed, analysis-only learning controls.
globalThis.PaperWorkspace=(()=>{
 let state=null,inventory=null,loaded=0,pending=false,active='market',generation=0,working=false,activityCursor=null,activityStarted=false,activityBusy=false;
 const time=v=>v&&Number.isFinite(Date.parse(v))?date(v):'—',yes=v=>v==null?'—':v?'Sí':'No';
 const text=(id,value)=>{$(id).textContent=value;},json=v=>JSON.stringify(v??'No disponible',null,2);
 const rows=(id,items,empty,count)=>table(id,items.length?items:[[empty,...Array(count-1).fill('—')]]);
 function finance(){
  const f=state?.finance,q=($('finance-filter').value||'').trim().toUpperCase();
  const match=r=>[r.symbol,r.client_order_id,r.broker_order_id,r.broker_id].some(v=>String(v||'').toUpperCase().includes(q));
  const orders=(f?.orders||[]).filter(match),fills=(f?.fills||[]).filter(match);
  text('finance-date',f?'Última conciliación: '+time(f.last_reconciled)+'. Valores contables confirmados; no son cotizaciones actuales.':'Sin lectura contable. Comprobar requisitos consulta y concilia; no inicia operaciones.');
  text('order-count',f?`${orders.length} de ${f.orders?.length||0} órdenes`:'Sin lectura disponible');text('fill-count',f?`${fills.length} de ${f.fills?.length||0} movimientos`:'Sin lectura disponible');
  rows('order-rows',orders.map(o=>[time(o.updated_at),o.symbol,o.side==='buy'?'Compra':'Venta',o.status,o.filled_qty,o.client_order_id]),'Sin órdenes en la lectura',6);
  rows('fill-rows',fills.map(o=>[time(o.transaction_time),o.symbol,o.side==='buy'?'Compra':'Venta',o.qty,o.price,o.client_order_id]),'Sin ejecuciones en la lectura',6);
  definition('finance-info',[['Conciliación',time(f?.last_reconciled)],['Bloqueo contable',f?f.blocked||'Sin bloqueo':'—'],['Sincronización',fmt(f?.synchronization)],['Control',fmt(f?.control)]]);text('exit-detail',json(f?.exit_actions));
  $('finance-events').replaceChildren(...(f?.events||[]).map(e=>{const a=node('article','');a.append(node('time',time(e.at)),node('p',e.kind+' · '+fmt(e.detail)));return a;}));
 }
 function render(){
  if(!state)return;const live=state.observation?.model_observation,obs=live||state.archive?.model_observation,m=obs?.metadata||{},s=obs?.summary||{},l=state.learning||{},e=state.execution||state.finance?.analysis;
  text('observation-note',live?(live.enabled?'Observación activa.':'Observación pausada.'):'Captura histórica; no es una recepción nueva.');
  definition('observation-info',[['Mercado',fmt(m.market)],['Última recepción',time(m.last_received_at)],['Último error',m.last_error||'Sin error registrado'],['Cadencia','Barras cerradas de un minuto'],['Latencia GET (ms)',m.latency_ms??m.get_latency_ms],['Diferencia de reloj (s)',m.clock_offset_seconds],['Modelo',obs?.model_sha256]]);
  table('observation-counts',[[s.registered,s.evaluated,s.pending,s.missing,s.invalid]]);text('observation-metrics','Métricas: '+fmt(s.metrics||s.scores||'No disponibles en esta lectura. Recopilar no entrena el modelo.'));
  text('execution-note',e?'Último ciclo guardado: '+time(e.observed_at||e.as_of||state.last_cycle)+'. Score de reglas y probabilidad son distintos.':'Sin ciclo de operaciones; observar no envía órdenes.');
  rows('decision-rows',(e?.ranking||[]).map(r=>[r.symbol,r.score??r.puntuacion,r.decision,(r.reasons||[]).join('; ')+' '+(r.policy_decision?.reason||'')]),'Sin decisiones de operaciones registradas',4);
  text('execution-detail',json(e?{execution:e.execution,exits:e.exits,decision:e.decision}:null));
  definition('learning-info',[['Modelo de análisis',l.active_model],['Estado',l.state],['Último candidato',l.last_candidate],['Trabajo manual',fmt(l.job)],['Entrenamiento automático','No'],['Promoción automática','No']]);
  rows('analysis-rows',Object.entries(state.candidate_analysis||{}).map(([symbol,a])=>[symbol,a.version,time(a.issued_at),probability(a.p_up_5m),probability(a.p_net)]),'Sin reanálisis separado disponible',5);
  const o=state.operations||{};definition('component-info',[['Entorno',state.environment==='alpaca_paper'?'Alpaca PAPER':'Prueba de software'],['Observación',live?(live.enabled?'Activa':'Pausada'):'No configurada'],['Entradas PAPER',o.entries_enabled?'Activadas':'Apagadas'],['Salidas propias',o.running?'Gestión activa':'Gestión apagada'],['Reinicio automático','No'],['Sesión propietaria',yes(o.owner_present)],['Último ciclo',time(state.last_cycle)],['Último error',o.last_error||'Sin error registrado']]);finance();catalog();
 }
 function catalog(){
  const l=inventory?.learning||{},o=state?.operations||{},stopped=!o.entries_enabled&&!o.running;
  const ready=inventory?.available===true&&!working&&state?.learning?.job?.state!=='running'&&stopped;
  const manifest=$('training-manifest').value,version=$('analysis-version').value,accepted=(l.versions||[]).filter(v=>v.accepted&&!v.synthetic);
  $('training-manifest').replaceChildren(new Option('Seleccionar datos elegibles…',''),...(l.manifests||[]).map(m=>new Option(m.version,m.id)));$('training-manifest').value=(l.manifests||[]).some(m=>m.id===manifest)?manifest:'';
  $('analysis-version').replaceChildren(new Option('Modelo congelado','frozen'),...accepted.map(v=>new Option(v.version,v.version)));$('analysis-version').value=accepted.some(v=>v.version===version)?version:'frozen';
  $('train-analysis').disabled=!ready||!$('training-manifest').value;$('promote-analysis').disabled=!ready||$('analysis-version').value===state?.learning?.active_model;$('rollback-analysis').disabled=!ready||!l.rollback_available;
  rows('candidate-rows',(l.versions||[]).map(v=>[v.version,yes(v.accepted),v.synthetic?'Prueba sintética':'Histórico elegible',(v.reasons||[v.reason]).filter(Boolean).join('; ')||'Consultar informe']),'Sin candidatos generados',4);
  text('workspace-note',inventory?.available?(!stopped?'Operaciones activas: cambios de análisis bloqueados.':!l.manifests?.length?'Sin manifiestos históricos elegibles preparados. No se usará el test ni el protocolo para entrenar.':'El catálogo se verifica de nuevo antes de entrenar.'):inventory?.reason||'Consultando inventario de informes…');
  const p=inventory?.protocol,s=p?.snapshot;text('protocol-note',p?.available?'Informe guardado al '+time(s.as_of)+'. '+p.reason:p?.reason||'Informe del protocolo no cargado.');
  definition('protocol-info',[['Protocolo',p?.protocol_id],['SHA256',p?.protocol_sha256],['Corte',time(s?.as_of)],['Registrados',s?.counts?.registered],['Evaluados',s?.counts?.evaluated],['Sesiones cerradas',s?.closed_sessions],['Sesiones con calidad',s?.qualified_sessions],['Ventana completa',yes(s?.window_complete)],['Conclusión',s?.conclusion]]);
  rows('protocol-rows',(s?.sessions||[]).map(r=>[r.session,r.status,r.registered,r.evaluated,r.missing,yes(r.quality_passed)]),'Sin sesiones publicadas verificables',6);
  rows('protocol-metrics',(s?.metrics||[]).map(r=>[r.target==='net_positive'?'Neto positivo':'Subida a 5m',r.model,r.n,r.brier,r.log_loss]),'Sin métricas verificables',5);
  const v=inventory?.validation;definition('validation-info',[['Aceptación independiente',yes(v?.accepted)],['Diagnóstico histórico (sesiones)',v?.diagnostic_sessions],['Señales sobre umbral',v?.threshold_signals],['Datos independientes no vistos',yes(v?.independent_unseen_data)],['Pagos de ejecución validados',yes(v?.execution_payoffs_validated)],['Sesiones posteriores elegibles',v?.eligible_forward_sessions],['Sesiones requeridas',v?.minimum_forward_sessions],['Conclusión',v?.verdict]]);
 }
 async function readInventory(force=false){
  if(!csrf||!state||pending||(!force&&loaded&&Date.now()-loaded<30000))return;const ticket=generation;pending=true;
  try{const value=await api('/api/workspace');if(ticket!==generation||!csrf)return;inventory=value;loaded=Date.now();}
  catch(e){if(ticket!==generation)return;inventory={available:false,reason:'Inventario unificado no disponible en esta instancia. Reinicia solo la candidata cuando no haya gestión activa; conserva el protocolo.'};loaded=Date.now();}
  finally{if(ticket===generation){pending=false;catalog();}}
 }
 async function learning(action){
  if(working)return;const selection=action==='train'?$('training-manifest').value:$('analysis-version').value;
  if(action==='train'&&!selection)return;
  if(!globalThis.confirm?.(action==='train'?'Crear un candidato con datos históricos elegibles. No cambia el protocolo ni habilita compras.':action==='promote'?'Cambiar únicamente el análisis a '+selection+'. No habilita compras.':'Volver al análisis anterior. No habilita compras.'))return;
  const ticket=generation;working=true;catalog();text('learning-result','Registrando solicitud manual…');
  try{const result=await api('/api/learning','POST',{action,selection,id:crypto.randomUUID()});if(ticket!==generation)return;text('learning-result',result.ok?'Trabajo solicitado. El estado se actualiza al finalizar; puedes seguir observando.':'No se inició el trabajo.');loaded=0;await refresh();await readInventory(true);}
  catch(e){if(ticket===generation)text('learning-result',e.message);}finally{if(ticket===generation){working=false;catalog();}}
 }
 $('finance-filter').addEventListener('input',finance);$('training-manifest').addEventListener('change',catalog);$('analysis-version').addEventListener('change',catalog);
 $('load-activity').addEventListener('click',async()=>{
  if(activityBusy||activityStarted&&activityCursor==null||!csrf)return;const ticket=generation;activityBusy=true;$('load-activity').disabled=true;
  try{const value=await api('/api/activity'+(activityCursor?'?before='+activityCursor:''));if(ticket!==generation||!csrf)return;
   for(const e of value.events||[]){const article=node('article','');article.append(node('time',time(e.at)),node('p',e.kind+' · '+fmt(e.detail)));$('activity-history').append(article);}
   activityCursor=value.next_before??null;activityStarted=true;text('activity-note',activityCursor?'Hay registros anteriores disponibles.':'Fin del historial guardado.');text('load-activity','Cargar registros anteriores');
  }catch(e){if(ticket===generation)text('activity-note',e.message);}finally{if(ticket===generation){activityBusy=false;$('load-activity').disabled=activityStarted&&activityCursor==null;}}
 });
 for(const [id,action] of [['train-analysis','train'],['promote-analysis','promote'],['rollback-analysis','rollback']])$(id).addEventListener('click',()=>learning(action));
 function update(value){state=value;render();if(['model','history','status'].includes(active))void readInventory();}
 function setView(value){active=value;if(['model','history','status'].includes(active))void readInventory();}
 function clear(){generation++;state=null;inventory=null;loaded=0;pending=false;working=false;activityCursor=null;activityStarted=false;activityBusy=false;$('activity-history').replaceChildren();text('activity-note','');$('load-activity').disabled=false;
  for(const id of ['order-rows','fill-rows','finance-events','finance-info','analysis-rows','learning-info','protocol-info','protocol-rows','protocol-metrics','validation-info','component-info','candidate-rows','decision-rows','observation-info','observation-counts'])$(id).replaceChildren();
  for(const id of ['execution-detail','execution-note','observation-note','observation-metrics','learning-result','protocol-note','workspace-note','finance-date','order-count','fill-count','exit-detail'])text(id,'');
 }
 return Object.freeze({update,setView,clear});
})();
