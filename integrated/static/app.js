'use strict';
const $=id=>document.getElementById(id);
let csrf=null,current=null,busy=false,timer=null;
const fmt=v=>v==null?'—':typeof v==='object'?JSON.stringify(v):String(v);
const date=v=>v?new Intl.DateTimeFormat('es-MX',{dateStyle:'short',timeStyle:'medium',timeZone:'America/Mexico_City'}).format(new Date(v)):'—';
const probability=v=>typeof v==='number'?(100*v).toFixed(2)+'%':'—';
function node(tag,text,cls=''){const e=document.createElement(tag);e.textContent=text;e.className=cls;return e;}
function table(id,rows){$(id).replaceChildren(...rows.map(values=>{const tr=document.createElement('tr');for(const v of values)tr.append(node('td',fmt(v)));return tr;}));}
function definition(id,rows){$(id).replaceChildren(...rows.flatMap(([a,b])=>[node('dt',a),node('dd',fmt(b))]));}
async function api(path,method='GET',data){const r=await fetch(path,{method,credentials:'same-origin',cache:'no-store',headers:{...(data?{'Content-Type':'application/json'}:{}),...(csrf?{'X-CSRF-Token':csrf}: {})},body:data?JSON.stringify(data):undefined});const b=await r.json();if(r.status===401){showLogin();throw new Error(b.error||'Inicia sesión');}if(!r.ok){const e=new Error(b.error||'Acción no disponible');e.body=b;throw e;}return b;}
function showLogin(){csrf=null;current=null;$('app').hidden=true;$('login').hidden=false;clearTimeout(timer);$('neural-frame').removeAttribute('src');$('neural-frame').hidden=true;}
function view(name){for(const el of document.querySelectorAll('.view'))el.hidden=el.id!=='view-'+name;for(const b of document.querySelectorAll('[data-view]'))b.classList.toggle('selected',b.dataset.view===name);$('page-title').textContent=({market:'Mercado',model:'Modelo',neural:'Red neuronal',history:'Históricos',portfolio:'Cartera',activity:'Actividad',status:'Estado'})[name];}
function render(s){current=s;const o=s.operations,p=s.profile,observed=s.observation?.model_observation||s.archive?.model_observation;
 if(s.environment==='software_test_fixture'){$('page-note').textContent='SIMULACIÓN OFFLINE · broker y observación sintéticos identificados. Sin red externa.';}
 $('operation-badge').textContent=o.entries_enabled?'SESIÓN PAPER HABILITADA':o.running?'ENTRADAS PAUSADAS':'OPERACIONES APAGADAS';$('operation-badge').classList.toggle('on',o.entries_enabled);
 $('controls-note').textContent=`Perfil ${p.version} · efectivo disponible · USD 10 por entrada · hasta diez posiciones · disparador 2%. Política: NO OPERAR.`;
 $('source').textContent=observed?.enabled?'Observación activa':s.archive?'Captura verificada':'Pendiente';$('received').textContent=date(observed?.metadata?.last_received_at||s.archive?.neural_explorer?.capture?.cut);
 const rows=observed?.rows||[];$('coverage').textContent=rows.filter(r=>r.prediction).length+' / '+rows.length+' con pronóstico';
 table('market-rows',rows.length?rows.map(r=>[r.symbol,probability(r.prediction?.p_up_5m),probability(r.prediction?.p_net),date(r.prediction?.issued_at),r.symbol==='SPY'?'Referencia':r.prediction?.stale?'Caducado':r.status]):[['—','—','—','—','Inicia observación para recibir datos']]);
 definition('model-info',[['Modelo activo',s.learning.active_model||'Congelado'],['SHA256',observed?.model_sha256||s.neural_explorer?.model?.model_sha256],['Umbral congelado','1.01 · NO OPERAR'],['Horizonte','5 minutos'],['Calibración','Platt · validación temporal separada'],['Seguimiento','REST · barras cerradas por minuto']]);
 $('learning-state').textContent='Estado del flujo: '+s.learning.state+'. No hay entrenamiento recurrente ni promoción automática.';
 if(!$('symbol').options.length){for(const r of rows)$('symbol').append(new Option(r.symbol,r.symbol));if(!rows.length)$('symbol').append(new Option('AAPL','AAPL'));}
 const f=s.finance;$('cash').textContent=f?'USD '+f.cash:'—';const positions=Object.entries(f?.positions||{}).filter(([,v])=>Number(v.qty)>0);$('positions').textContent=positions.length+' / 10';table('portfolio-rows',positions.map(([symbol,v])=>[symbol,v.qty,v.cost,v.realized]));
 $('portfolio-note').textContent=f?(f.notice||'Contabilidad confirmada por FILL; no se deducen ejecuciones de variaciones de saldo.'):'Libro independiente sin preparar. Los saldos originales permanecen intactos.';
 $('protection-issues').replaceChildren(...(f?.protection_issues||[]).map(x=>node('li',x,'fail')),...(f?.exit_actions||[]).map(x=>node('li','Salida '+x.reason+' · '+x.state+' · '+x.identity,x.state==='observed'?'pass':'fail')));
 const labels={budget:'Presupuesto',per_entry_usd:'Máximo por entrada USD',max_positions:'Máximo de posiciones',stop_trigger_fraction:'Disparador de pérdida',take_profit_fraction:'Take-profit',daily_cutoff:'Corte diario',margin:'Margen',new_spy_purchases:'Nuevas compras SPY',protection:'Protección exigida',max_holding_minutes:'Salida por tiempo (minutos)',deteriorated_observations:'Observaciones de deterioro',execution_policy:'Política de ejecución',minimum_net_expectation_bps:'Expectativa neta mínima (pb)',monitor_seconds:'Seguimiento REST (segundos)',fractional_protection_verified:'Fracciones con protección verificadas'};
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
for(const b of document.querySelectorAll('[data-action]'))b.addEventListener('click',async()=>{if(busy)return;busy=true;const buttons=[...document.querySelectorAll('[data-action]')];buttons.forEach(x=>x.disabled=true);$('action-result').textContent='Comprobando y registrando…';try{const result=await api('/api/control','POST',{action:b.dataset.action,id:crypto.randomUUID()});$('action-result').textContent=result.ok?'Control registrado. '+(b.dataset.action==='start'?'Sesión habilitada; el modelo conserva NO OPERAR.':''):(result.error||'Bloqueado');}catch(e){$('action-result').textContent=e.message;if(e.body?.checks)current.preflight=e.body.checks;}finally{busy=false;buttons.forEach(x=>x.disabled=false);clearTimeout(timer);if(csrf)await refresh();}});
$('open-neural').addEventListener('click',()=>{$('neural-frame').src='/neural/';$('neural-frame').hidden=false;});
$('history-form').addEventListener('submit',async e=>{e.preventDefault();try{const data=await api('/api/history/'+encodeURIComponent($('symbol').value));table('history-rows',(data.bars||[]).slice(-100).reverse().map(r=>[r.date||r.t,r.close??r.c]));$('history-note').textContent=data.reason||'Consulta de caché local. Fechas y procedencia conservadas; sin nuevas descargas por interacción.';}catch(error){$('history-note').textContent=error.message;}});
enter().catch(()=>showLogin());
