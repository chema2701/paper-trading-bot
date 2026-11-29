'use strict';
// External OKX DEMO account (OKX virtual funds). Mercado keeps observation, activation, pauses, decisions and the analysed universe;
// Cartera is the single portfolio view (positions, chart, orders, fills, history and costs). Every figure comes from the local server,
// which only relays what OKX answered or pushed: nothing is interpolated or invented. Viewing, sorting, filtering or selecting never
// sends an order: the only POSTs are the explicit buttons of Mercado and the universe settings form.
// Refresh: Mercado every 3 s (/api/okx/state); Cartera every 1 s from memory (/api/okx/live, no OKX request) plus the full portfolio
// every 10 s. Everything pauses while the tab is hidden; the bot keeps managing positions on the server.
(()=>{
const NS='http://www.w3.org/2000/svg';
let S=null,P=null,L=null,view='',env='mexc',busy=false,pending=null,bound=false,offline=null,lastLiveSig='',lastLiveAt=0;
const timers={state:0,pf:0,live:0,chart:0};
let chartInst='',chartData=null,selected='',sortKey='opened',sortDir=-1;
const t=v=>v==null||v===''?'—':String(v);
const n=(v,d=2)=>v==null||v===''||isNaN(Number(v))?'—':Number(v).toLocaleString('es-MX',{minimumFractionDigits:d,maximumFractionDigits:d});
const px=v=>{if(v==null||v===''||isNaN(Number(v)))return '—';const x=Math.abs(Number(v)),d=x>=1000?2:x>=1?4:x>=0.01?6:8;return Number(v).toLocaleString('es-MX',{maximumFractionDigits:d});};
const sg=(v,d=2)=>v==null||v===''?'—':(Number(v)>0?'+':'')+n(v,d);
const cls=v=>v==null||v===''||Number(v)===0?'neutral':Number(v)>0?'pos':'neg';
const when=v=>{if(!v)return '—';const d=new Date(typeof v==='number'?v:v);return isNaN(d)?String(v):d.toLocaleString('es-MX',{timeZone:'America/Mexico_City',hour12:false});};
const hms=v=>{if(!v)return '—';const d=new Date(v);return isNaN(d)?String(v):d.toLocaleTimeString('es-MX',{timeZone:'America/Mexico_City',hour12:false});};
const el=(tag,attrs,...kids)=>{const e=document.createElement(tag);for(const[k,v]of Object.entries(attrs||{})){if(k==='text')e.textContent=v;else if(k.startsWith('on'))e.addEventListener(k.slice(2),v);else if(v!==false&&v!=null)e.setAttribute(k,v===true?'':v);}for(const c of kids)if(c!=null)e.append(c);return e;};
const sv=(tag,attrs,...kids)=>{const e=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs||{}))if(k==='text')e.textContent=v;else if(v!=null)e.setAttribute(k,String(v));for(const c of kids)if(c!=null)e.append(c);return e;};
const td=(v,c)=>el('td',{text:t(v),class:c||false});
function rows(id,list,cells,empty,cols){$(id).replaceChildren(...(list&&list.length?list.map(x=>{const tr=el('tr');for(const c of cells(x))tr.append(c instanceof Node?c:td(c));return tr;}):[el('tr',{},el('td',{colspan:cols,text:empty}))]));}
const PHASE={sin_clave:'Sin clave demo',sin_comprobar:'Pendiente de comprobación',lista:'Lista para observar',observando:'Observando · sin operar',operando:'Operando en OKX DEMO'};
const MODE={'1':'Spot','2':'Futuros','3':'Margen multimoneda','4':'Margen de cartera'};
const AUTH={autorizado:'Autorizado (OKX aceptó una orden)',bloqueado:'Bloqueado: OKX 50123',recomprobar:'Por volver a comprobar',sin_verificar:'Sin verificar'};
const authOf=i=>((S&&S.authorization&&S.authorization.by_instrument)||{})[i]||'sin_verificar';
function orderClass(o){const f=Number(o.acc_fill_sz||0);
 return o.status==='rejected'?['Rechazada por OKX','fail']:['canceled','mmp_canceled'].includes(o.status)?(f>0?['Cancelada con ejecución parcial','warn']:['Cancelada sin ejecución','']):
  o.status==='partially_filled'?['Parcialmente ejecutada','warn']:o.status==='filled'?['Ejecutada','pass']:o.status==='live'?['Viva en OKX','']:
  o.status==='uncertain'?['Incierta: se concilia por clOrdId','warn']:o.status==='not_received'?['No recibida por OKX','fail']:[o.status||'—',''];}
const hidden=()=>typeof document.hidden==='boolean'&&document.hidden;
const store=(k,v)=>{try{if(v===undefined)return localStorage.getItem(k);localStorage.setItem(k,v);}catch(_){}return null;};

// ---- scheduling: only what is on screen, nothing while the tab is hidden ------------------------------------
function stop(){for(const k of Object.keys(timers)){clearTimeout(timers[k]);timers[k]=0;}}
const ENV_VIEWS=['model','neural','history','activity'];
function schedule(){stop();if(hidden())return;
 if(view==='market'&&env==='okx')loopState();
 if(ENV_VIEWS.includes(view)&&env==='okx')loopEnv();
 if(view==='portfolio'){loopPortfolio();loopLive();timers.chart=setTimeout(chartLoop,60000);}}
async function loopEnv(){clearTimeout(timers.state);
 try{S=await api('/api/okx/state');offline=null;renderEnv();}catch(e){const n=$('okx-model-stage');if(n)n.textContent='No disponible: '+e.message;}
 if(ENV_VIEWS.includes(view)&&env==='okx'&&!hidden())timers.state=setTimeout(loopEnv,10000);}
async function loopState(){clearTimeout(timers.state);
 try{S=await api('/api/okx/state');offline=null;render();}catch(e){$('okx-phase').textContent='No disponible';$('okx-result').textContent=e.message;}
 if(view==='market'&&env==='okx'&&!hidden())timers.state=setTimeout(loopState,3000);}
async function loopPortfolio(){clearTimeout(timers.pf);
 try{P=await api('/api/okx/portfolio');offline=null;renderPortfolio();}catch(e){offline=new Date().toISOString();renderLive();}
 if(view==='portfolio'&&!hidden())timers.pf=setTimeout(loopPortfolio,10000);}
async function loopLive(){clearTimeout(timers.live);
 try{const l=await api('/api/okx/live');offline=null;L=l;mergeLive();}catch(e){offline=offline||new Date().toISOString();renderLive();}
 if(view==='portfolio'&&!hidden())timers.live=setTimeout(loopLive,1000);}
function chartLoop(){if(view==='portfolio'&&!hidden()&&chartInst)loadChart(chartInst);timers.chart=setTimeout(chartLoop,60000);}

// ---- environment switch (view only: both environments keep running) -------------------------------------
function setEnv(name,save=true){env=name==='okx'?'okx':'mexc';const v=$('view-market');v.dataset.env=env;$('okx-demo').hidden=env!=='okx';
 for(const id of ['view-model','view-neural','view-history','view-activity']){const x=$(id);if(x)x.dataset.env=env;}
 for(const b of document.querySelectorAll('[data-env]'))if(b.tagName==='BUTTON'){const on=b.dataset.env===env;b.classList.toggle('selected',on);b.setAttribute('aria-selected',String(on));}
 if(view==='market')$('page-title').textContent=env==='okx'?'Centro de operaciones · OKX DEMO':'Centro de operaciones MEXC';
 if(save)store('paper-env',env);schedule();}

// ---- Mercado ----------------------------------------------------------------------------------------------
function render(){
 if(!S)return;const phase=$('okx-phase');phase.textContent=PHASE[S.phase]||S.phase;phase.classList.toggle('on',S.trading);
 const done={1:S.credentials.configured,2:S.check_valid,3:S.observing,4:S.trading};
 for(const li of document.querySelectorAll('#okx-steps li'))li.classList.toggle('done',!!done[li.dataset.step]);
 const intr=$('okx-interrupted');intr.hidden=!S.interrupted_session;intr.textContent=S.interrupted_session?`La sesión de operaciones iniciada ${when(S.interrupted_session)} se interrumpió (cierre o reinicio). El bot reconcilia y gestiona las posiciones abiertas, pero no abre entradas hasta que pulses «Iniciar operaciones demo».`:'';
 $('okx-blockers').replaceChildren(...(S.trading?[]:S.blockers.map(b=>el('li',{class:'warn',text:'Para operar falta: '+b}))),...S.errors.map(e=>el('li',{class:'fail',text:e})));
 $('okx-observe').textContent=S.observing?'Detener observación':'Iniciar observación';
 $('okx-observe').disabled=!S.check_valid&&!S.observing;$('okx-trade').disabled=S.trading||S.blockers.length>0;$('okx-pause').disabled=!S.trading;
 $('okx-close-all').disabled=!S.positions.length;
 const c=S.credentials;$('okx-cred-status').textContent=c.configured?`Clave guardada (${c.storage}) · huella ${c.fingerprint} · ${when(c.saved_at)}. La clave no se muestra ni se envía al navegador.`:(c.error||'Sin clave guardada.')+(c.dpapi===false?' Este sistema no ofrece DPAPI: no se puede guardar.':'');
 $('okx-cred-delete').disabled=!c.configured;if(c.configured&&!S.check)$('okx-setup').open=false;else if(!c.configured)$('okx-setup').open=true;
 const ch=S.check,sec=ch&&ch.sections;
 $('okx-check-at').textContent=ch?(sec?sec.summary:(ch.passed?'Comprobación anterior a esta versión: repítela para ver spot y perpetuos por separado':'Con fallos'))+' · '+when(ch.at)+(S.check_valid||!ch.passed?'':' · caducada'):'Sin comprobar';
 $('okx-check-at').classList.toggle('on',!!(ch&&ch.passed&&S.check_valid));
 renderSections(sec);
 $('okx-check-steps').replaceChildren(...(ch?ch.steps:[]).map(s=>el('li',{class:s.ok?'pass':s.required?'fail':'warn'},el('b',{text:(s.ok?'✓ ':s.required?'✗ ':'! ')+s.name}),el('span',{text:' — '+s.detail}))));
 renderMini();renderUniverse();renderAuth();renderDecisions();renderData();renderProfile();
 $('okx-offline').textContent=S.closed_computer;$('okx-separation').textContent=S.separation;
}
function renderSections(sec){
 const box=$('okx-check-sections');if(!box)return;
 if(!sec){box.replaceChildren(el('p',{class:'fine',text:S&&S.check?'Esta comprobación se hizo con la versión anterior, que no separaba spot, perpetuos ni la autorización por instrumento. Pulsa «Comprobar conexión y requisitos».':'Sin comprobar todavía.'}));return;}
 const a=sec.authorization||{};
 box.replaceChildren(
  el('div',{class:'okx-sec '+(sec.connection.ok?'pass':'fail')},el('b',{text:'Conexión y autenticación'}),el('strong',{text:sec.connection.ok?'Correctas':'Con fallos'}),el('small',{text:sec.connection.text})),
  el('div',{class:'okx-sec '+(sec.spot.ok?'pass':'fail')},el('b',{text:'Spot'}),el('strong',{text:sec.spot.ok?'Habilitado':'Bloqueado'}),el('small',{text:sec.spot.reason||'Cumple los requisitos: el bot puede operar spot (solo largos).'})),
  el('div',{class:'okx-sec '+(sec.swap.ok?'pass':'fail')},el('b',{text:'Perpetuos'}),el('strong',{text:sec.swap.ok?'Habilitados':'Bloqueados'}),el('small',{text:sec.swap.reason||'Cumplen los requisitos.'})),
  el('div',{class:'okx-sec warn'},el('b',{text:'Autorización de instrumentos'}),el('strong',{text:`${(a.authorized||[]).length} con evidencia · ${(a.blocked||[]).length} bloqueados`}),
   el('small',{text:'El resto, sin verificar. '+(a.text||'')})));
}
function renderAuth(){
 const A=S.authorization||{},c=A.counts||{},blocked=A.blocked||[];
 $('okx-auth-badge').textContent=`${blocked.length} bloqueado(s) · ${(A.authorized||[]).length} autorizado(s)`;$('okx-auth-badge').classList.toggle('warn',blocked.length>0);
 $('okx-auth-source').textContent=A.source||'';
 $('okx-auth-tiles').replaceChildren(tile('Observados',t(A.observed),'Instrumentos que el bot analiza ahora'),
  tile('Autorizados',t(c.autorizado),'OKX aceptó al menos una orden del bot','pass'),
  tile('Bloqueados por permisos',t(c.bloqueado),'OKX respondió 50123/50124: sin nuevas entradas',c.bloqueado?'warn':''),
  tile('Por volver a comprobar',t(c.recomprobar),'Se intentará una sola vez con la próxima señal'),
  tile('Sin verificar',t(c.sin_verificar),'Sin respuesta de OKX todavía: no se presentan como operables'));
 rows('okx-auth-blocked',[...blocked,...(A.rechecking||[]).map(i=>({inst_id:i,state:'recomprobar'}))],b=>[b.inst_id,td(b.state==='recomprobar'?'Por volver a comprobar':'Bloqueado',b.state==='recomprobar'?'warn':'fail'),
  b.code?`${b.code}: ${b.message||''} (${b.meaning||''})`:'—',t(b.rejections),when(b.first_rejected_at),when(b.last_rejected_at)],'Ningún instrumento bloqueado por permisos',6);
 $('okx-auth-ok').textContent=(A.authorized||[]).length?`Autorizados con evidencia de OKX: ${A.authorized.join(', ')}.`:'Todavía no hay instrumentos con evidencia de autorización.';
 $('okx-recheck').disabled=!blocked.length;
}
function tile(label,value,sub,klass,title){return el('div',{class:'mx-tile',title:title||false},el('span',{text:label}),el('strong',{text:value,class:klass||false}),el('small',{text:sub||''}));}
function renderMini(){
 const a=S.account,pos=S.positions,cap=S.capabilities||{},pp=cap.positions||{};
 const unreal=pos.reduce((s,p)=>s+Number(p.unrealized||0),0);
 $('okx-mini').replaceChildren(tile('Posiciones del bot',`${pos.length} / ${t(pp.max)}`,`${t(pp.available)} cupos libres · máx. ${t((S.profile.valid||{}).per_entry_usd)} USDT por entrada`),
  tile('No realizado (bot)',sg(unreal,4)+' USDT','Con la última cotización recibida',cls(unreal)),
  tile('Patrimonio de la cuenta',a.total_eq?n(a.total_eq)+' USD':'—','Dato de OKX: incluye los fondos iniciales de la demo'),
  tile('Modo de cuenta',a.config?MODE[a.config.acctLv]||a.config.acctLv:'—',a.config?(a.config.acctLv==='1'?'Perpetuos no operables':'Spot y perpetuos'):'Sin datos todavía',a.config&&a.config.acctLv==='1'?'warn':''));
}
function capTile(c,extra){if(!c)return tile('—','—','');const blocked=!!c.reason;
 return tile(c.label,`${t(c.observed)} / ${t(c.requested)}`,blocked?c.reason:`observados / solicitados${c.pinned?` (+${c.pinned} vigilado${c.pinned>1?'s':''} por posición abierta)`:''} · existen ${t(c.catalog)} (live ${t(c.live)}${c.account==null?'':`, disponibles para la cuenta ${c.account}`}) · elegibles ${t(c.eligible)} · con cotización reciente ${t(c.receiving)} · clave: ${t(c.authorized)} autorizados, ${t(c.blocked)} bloqueados, ${t(c.unverified)} sin verificar · operables ahora ${t(c.operable_now)}${extra||''}`,blocked?'warn':(c.observed<c.requested||c.blocked?'warn':''));}
function gapLines(c){if(!c)return [];const head=`${c.label}: solicitados ${t(c.requested)}, observados ${t(c.observed)}${c.pinned?` (+${c.pinned} por posición abierta)`:''}, operables ahora ${t(c.operable_now)}.`;
 if(c.reason)return [`${head} Motivo principal: ${c.reason}`];
 const parts=(c.gap_reasons||[]).map(r=>`${r.label}: ${r.count}`);
 return [`${head} ${c.gap?`Faltan ${c.gap} para el objetivo; no se relajan filtros para llenarlo.`:'Objetivo cubierto.'} Instrumentos descartados o limitados por motivo (uno puede tener varios): ${parts.join(' · ')||'ninguno'}.`];}
function renderUniverse(){
 const u=S.universe||{},cap=S.capabilities||{},cov=S.coverage||{},pp=cap.positions||{},rep=u.report||{},cfg=S.account.config;
 $('okx-universe-at').textContent=u.refreshed_at?`Actualizado ${hms(u.refreshed_at)} · cada ${t(((S.profile.valid||{}).universe||{}).refresh_minutes)} min`:'Sin actualizar';
 $('okx-cap').replaceChildren(capTile(cap.spot),capTile(cap.swap),
  tile('Posiciones abiertas',`${t(pp.open)} / ${t(pp.max)}`,`${t(pp.available)} cupos libres. Más activos analizados no implica más operaciones.`),
  tile('Reglas',`${t((cov.rules||{}).instruments)}`,(cov.rules||{}).text||''),
  tile('Cobertura neuronal',`${t((cov.neural||{}).instruments)}`,(cov.neural||{}).text||'',(cov.neural||{}).instruments?'':'neutral'));
 const lim=[...(u.limitations||[])];
 if(cfg&&cfg.acctLv==='1'&&!lim.some(x=>x.includes('modo Spot')))lim.unshift('La cuenta demo está en modo Spot: los perpetuos requieren cambiar el modo de la cuenta demo a Futuros o Margen multimoneda en la web/app de OKX. Este programa no lo cambia por ti.');
 if(u.refreshed_at&&!u.account_checked)lim.push('Disponibilidad para tu cuenta sin verificar (GET /account/instruments no respondió): se usó el catálogo público.');
 if(S.key){const A=S.authorization||{};lim.push(`Clave API: permisos generales ${t(S.key.perm)} · ${S.key.ip_bound?'vinculada a IP':'sin IP vinculada'}. Además, OKX puede limitar en la clave las criptomonedas operables: ${(A.blocked||[]).length} instrumento(s) rechazados con 50123 (sin nuevas entradas) y el resto sin verificar hasta que OKX responda a una orden. El programa no amplía permisos ni cambia la clave.`);}
 if(u.error)lim.push('Error al actualizar: '+u.error);
 if((u.pinned||[]).length)lim.push(`Vigilados por tener posición abierta aunque estén fuera de la selección: ${u.pinned.join(', ')}.`);
 $('okx-limits').replaceChildren(...lim.map(x=>el('li',{text:x})));
 $('okx-gap').replaceChildren(...[...gapLines(cap.spot),...gapLines(cap.swap)].map(x=>el('li',{text:x})));
 $('okx-coverage').textContent=(cov.neural||{}).text?`Modelo neuronal: ${(cov.neural||{}).text} Reglas: ${(cov.rules||{}).text||''}`:'';
 const lims=S.universe_limits||{},f=$('okx-universe-form'),cur=(S.profile.valid||{}).universe||{};
 if(f&&f.elements&&!f.dataset.dirty)for(const k of ['spot','swap','refresh_minutes']){const i=f.elements[k];if(!i)continue;const r=lims[k]||[0,60];i.min=r[0];i.max=r[1];if(cur[k]!=null)i.value=cur[k];}
 const q=S.quotes||{},chosen=[...((rep.spot||{}).chosen||[]),...((rep.swap||{}).chosen||[])],seen=new Set(chosen.map(c=>c.inst_id));
 const pins=(u.pinned||[]).filter(i=>!seen.has(i)).map(i=>({inst_id:i,market:i.endsWith('-SWAP')?'swap':'spot',pinned:true}));
 const age=i=>q[i]?q[i].age_s:null;
 rows('okx-observed',[...chosen,...pins],c=>[c.inst_id,c.market==='swap'?'Perpetuo':'Spot',c.volume_usd==null?'—':n(c.volume_usd,0),c.spread_bps==null?'—':`${n(c.spread_bps,1)} pb`,
  c.depth_usd==null?'—':`${n(c.depth_usd,0)} USDT`,c.min_cost==null?'—':`${n(c.min_cost,2)} USDT`,
  td(age(c.inst_id)==null?'sin dato':`${t(age(c.inst_id))} s ${q[c.inst_id]&&q[c.inst_id].source==='websocket'?'WS':'REST'}`,age(c.inst_id)==null||age(c.inst_id)>10?'warn':''),
  td(AUTH[authOf(c.inst_id)]||authOf(c.inst_id),authOf(c.inst_id)==='autorizado'?'pass':authOf(c.inst_id)==='bloqueado'?'fail':'warn'),
  c.pinned?'Posición abierta: vigilado siempre':'Seleccionado por volumen'],u.refreshed_at?'Ningún instrumento observado':'El universo se calcula al iniciar la observación',9);
 const term=($('okx-discard-filter').value||'').toLowerCase(),disc=(u.discarded||[]).filter(d=>!term||(d.inst_id+' '+d.reasons.join(' ')).toLowerCase().includes(term));
 $('okx-discard-count').textContent=String(u.discarded_total||0);
 rows('okx-discarded',disc.slice(0,300),d=>[d.inst_id,d.market==='swap'?'Perpetuo':'Spot',n(d.volume_usd,0),d.spread_bps==null?'—':`${n(d.spread_bps,1)} pb`,d.reasons.join(' · ')],'Sin descartes',5);
}
function renderDecisions(){
 $('okx-policy').textContent=S.policy.id;$('okx-policy-text').textContent=S.policy.text+' '+S.policy.neural;
 const list=Object.entries(S.decisions).map(([k,v])=>Object.assign({inst:k},v));
 rows('okx-decisions',list,d=>[d.inst==='_session'?'Sesión':d.inst,td(d.decision==='bloqueada_permiso'?'bloqueada: sin permiso de la clave':d.decision,d.decision==='entrada enviada'?'pass':['descartada','error','bloqueada_permiso','rechazada por OKX'].includes(d.decision)?'fail':''),(d.reasons||[]).join(' · '),when(d.at)],
  S.trading?'Esperando la primera vela cerrada':'Las decisiones se calculan al iniciar operaciones demo',4);
}
function renderData(){
 const line=(k,v)=>[el('dt',{text:k}),el('dd',{text:v})];const st=S.streams,perf=S.performance||{},cy=perf.cycle||{},da=perf.data||{};
 const ws=k=>st[k]?`${st[k].connected?'conectado':'desconectado'}${st[k].logged_in?' e identificado':''} · ${st[k].subscriptions} suscripciones · ${st[k].messages_per_minute} mensajes/min · último hace ${t(st[k].last_message_age_s)} s · reconexiones ${st[k].reconnects}${st[k].error?' · '+st[k].error:''}`:'sin iniciar';
 $('okx-data').replaceChildren(...line('Frecuencia',S.data.frequency),...line('WebSocket público',ws('public')),...line('WebSocket privado',ws('private')),
  ...line('Universo',`${(S.universe.spot||[]).length} spot · ${(S.universe.swap||[]).length} perpetuos · actualizado ${when(S.universe.refreshed_at)}${S.universe.error?' · '+S.universe.error:''}`),
  ...line('Ciclo de gestión',cy.last_ms==null?'—':`último ${n(cy.last_ms,0)} ms (gestión de posiciones ${n(cy.manage_ms,0)} ms) · máximo ${n(cy.max_ms,0)} ms · ${t(cy.count)} ciclos`),
  ...line('Hilo de datos',da.pass_ms==null?'—':`última pasada ${n(da.pass_ms,0)} ms · velas pedidas este minuto ${t(da.polled_this_minute)} de ${t(da.watched)} · pendientes ${t(da.due)}`),
  ...line('Velas recibidas',Object.entries(S.data.bars_received).map(([k,v])=>`${k}: ${v}`).join(' · ')||'—'),
  ...line('Mantenimiento OKX',S.system.ongoing&&S.system.ongoing.length?S.system.ongoing.map(x=>x.title).join('; '):`ninguno en curso (comprobado ${when(S.system.checked_at)})`));
 const q=Object.entries(S.quotes);rows('okx-quotes',q,([k,v])=>v?[k,v.bid,v.ask,v.source==='websocket'?'WebSocket':'REST',td(`${t(v.age_s)} s`,Number(v.age_s)>10?'warn':'')]:[k,'—','—','—','sin dato'],'Sin cotizaciones (observación detenida)',5);
 const Ls=S.learning||{};const fresh=Ls.fresh_bars||{};
 const la=Ls.last_attempt;
 $('okx-learning').replaceChildren(...line('Etapa',t(Ls.stage)),
  ...line('Entrenamiento en marcha',Ls.running?`sí: ${Ls.running.market} desde ${when(Ls.running.started_at)}`:'no'),
  ...line('Intentos / entrenamientos completos',`${t(Ls.attempts)} intento(s) · ${t(Ls.completed_trainings)} entrenamiento(s) completo(s) · ${t(Ls.insufficient_attempts)} detenido(s) por datos insuficientes`),
  ...line('Último intento',la?`${la.market} · ${when(la.finished_at)} · ${la.status}${la.counts_as_training?'':' (no cuenta como entrenamiento)'} · ${t(la.reason)}`:'ninguno'),
  ...line('Próxima comprobación',when(Ls.next_cycle_at)),
  ...line('Datos nuevos para la próxima prueba',Object.entries(fresh).map(([m,v])=>`${m}: ${v.bars}/${v.needed} barras`).join(' · ')||'—'),
  ...line('Modelos OKX publicados',Object.entries((Ls.registry||{}).published||{}).filter(([,v])=>v).map(([m,v])=>`${m}: ${v}`).join(' · ')||'ninguno: deciden las reglas experimentales'),
  ...line('Detalle completo','Vista Modelo (con el entorno OKX DEMO seleccionado)'));
}
function renderProfile(){
 const p=S.profile,v=p.valid||{},line=(k,x)=>[el('dt',{text:k}),el('dd',{text:x})];
 $('okx-profile').replaceChildren(...line('Archivo',t(p.path)+(p.created?' (creado desde el perfil MEXC)':'')),...(p.error?line('Error',p.error):[]),
  ...line('Presupuesto por entrada',`${t(v.per_entry_usd)} USDT = exposición nominal + comisión estimada de entrada (límite fijo: 10 USDT)`),
  ...line('Posiciones simultáneas',`${t(v.max_open_positions)} (solo OKX DEMO; límite fijo: 10)`),...line('Stop / objetivo',`${(Number(v.stop_loss_pct)*100).toFixed(2)} % / ${(Number(v.take_profit_pct)*100).toFixed(2)} %`),
  ...line('Tiempo máximo',`${t(v.max_hold_minutes)} min`),...line('Límite diario',v.daily_loss_limit_enabled?`${v.max_daily_loss} USDT`:'desactivado'),
  ...line('Perpetuos',v.swap?`${v.swap.enabled?'activos':'inactivos'} · apalancamiento ${v.swap.leverage}x (solo margen) · cortos ${v.swap.allow_short?'sí':'no'}`:'—'),
  ...line('Spot',v.spot?(v.spot.enabled?'activo (solo largos)':'inactivo'):'—'),
  ...line('Universo',v.universe?`${v.universe.spot} spot · ${v.universe.swap} perpetuos · cada ${v.universe.refresh_minutes} min`:'—'));
 rows('okx-diffs',p.differences||[],d=>[d.field,d.mexc,d.okx],'—',3);
}

// ---- Cartera ------------------------------------------------------------------------------------------------
function liveBadge(){
 const b=$('okx-pf-live'),st=(L&&L.streams)||(P&&P.streams)||{},pub=st.public,stale=(L&&L.stale)||[];
 let text='En vivo · WebSocket',k='on';
 if(offline){text='Sin conexión con el servidor local';k='fail';}
 else if(P&&!P.observing){text='Observación detenida: valores congelados';k='warn';}
 else if(pub&&!pub.connected){text='WebSocket público desconectado: cotizaciones REST o antiguas';k='warn';}
 else if(!pub){text='Sin flujo WebSocket de cotizaciones';k='warn';}
 if(!offline&&stale.length){text=(k==='on'?'':text+' · ')+`${stale.length} cotización(es) antigua(s) > ${P?P.stale_after_s:10} s`;k='warn';}
 b.textContent=text;b.classList.toggle('on',k==='on');b.classList.toggle('warn',k==='warn');b.classList.toggle('fail',k==='fail');
 const sm=(P&&P.summary)||{};
 $('okx-pf-updated').textContent=offline?`Últimos datos recibidos: ${hms(lastLiveAt?new Date(lastLiveAt).toISOString():null)} · reintentando`:
  `Cotizaciones ${hms(L&&L.at)} · saldo OKX ${hms(sm.balance_at)} · cartera ${hms(sm.at)}`;
}
function renderLive(){if(view==='portfolio')liveBadge();}
function mergeLive(){
 lastLiveAt=Date.now();if(!P){liveBadge();return;}
 const byId=new Map((L.positions||[]).map(p=>[p.position_id,p]));
 if(byId.size!==P.positions.length||P.positions.some(p=>!byId.has(p.position_id))){loopPortfolio();return;}   // opened/closed: reload the book
 const sig=JSON.stringify(L.positions)+JSON.stringify(L.stale)+JSON.stringify(L.streams&&L.streams.public&&L.streams.public.connected);
 for(const p of P.positions)Object.assign(p,byId.get(p.position_id));
 P.summary.bot_unrealized=L.unrealized;P.summary.valuation_complete=L.complete;
 if(L.total_eq)P.summary.account_equity=L.total_eq;if(L.balance_at)P.summary.balance_at=L.balance_at;
 if(sig!==lastLiveSig){lastLiveSig=sig;renderTiles();renderPositions();if(chartData)drawChart();}
 liveBadge();
}
function renderPortfolio(){
 if(!P)return;renderTiles();renderPositions();renderOthers();renderOrders();renderHistory();liveBadge();
 $('okx-pf-attribution').textContent=P.summary.attribution;
 const insts=[...new Set([...P.positions.map(p=>p.inst_id),...P.closed.map(p=>p.inst_id)])],sl=$('okx-chart-inst'),key=insts.join(',');
 if(sl.dataset.key!==key){sl.dataset.key=key;sl.replaceChildren(...insts.map(i=>el('option',{value:i,text:i})));}
 const want=selected&&insts.includes(selected)?selected:(store('okx-pf-selected')&&insts.includes(store('okx-pf-selected'))?store('okx-pf-selected'):insts[0]||'');
 if(want){sl.value=want;if(want!==chartInst)select(want,false);}else{chartInst='';chartData=null;$('okx-chart').replaceChildren();globalThis.PaperAnalysis?.clear('okx');$('okx-chart-note').textContent='Sin posiciones ni historial todavía: la gráfica aparece al pulsar una posición.';}
}
function renderTiles(){
 const sm=P.summary,u=sm.usdt;
 $('okx-pf-tiles').replaceChildren(
  tile('Patrimonio de la cuenta',sm.account_equity?n(sm.account_equity)+' USD':'—',`Dato de OKX · incluye fondos iniciales · ${hms(sm.balance_at)}`,'',sm.attribution),
  tile('Efectivo USDT',u?n(u.avail):'—',u?`Disponible · patrimonio USDT ${n(u.eq)}`:'Sin saldo todavía'),
  tile('Exposición del bot',n(sm.bot_exposure,2)+' USDT',`${sm.open_count} / ${t(sm.max_positions)} posiciones · spot invertido ${n(sm.bot_spot_invested,2)}`),
  tile('Margen del bot',n(sm.bot_margin,2)+' USDT','Perpetuos en margen aislado'),
  tile('No realizado (bot)',sg(sm.bot_unrealized,4)+' USDT',sm.valuation_complete?'Última cotización · sin comisión de cierre':'Incompleto: falta la cotización de alguna posición',sm.valuation_complete?cls(sm.bot_unrealized):'warn'),
  tile('Realizado (bot)',sg(sm.bot_realized,4)+' USDT','Posiciones cerradas, neto de comisiones',cls(sm.bot_realized)),
  tile('Comisiones pagadas',n(sm.fees_paid,4)+' USDT',`Abiertas ${n(sm.fees_open,4)} · cerradas ${n(sm.fees_closed,4)}`));
}
function spark(points,dir){
 if(!points||points.length<2)return el('span',{class:'okx-spark-empty',text:'sin velas'});
 const W=96,H=28,v=points.map(p=>p[1]),lo=Math.min(...v),hi=Math.max(...v),sp=hi-lo||hi*1e-6||1;
 const d=points.map((p,i)=>`${i?'L':'M'}${(i/(points.length-1)*W).toFixed(1)} ${(H-2-(p[1]-lo)/sp*(H-4)).toFixed(1)}`).join(' ');
 const up=v[v.length-1]>=v[0],good=dir==='short'?!up:up;
 return sv('svg',{class:'okx-spark',viewBox:`0 0 ${W} ${H}`,width:W,height:H,role:'img','aria-label':`Cierres 1 m: ${points.length} velas`},
  sv('title',{text:`Cierres de 1 minuto de OKX (${points.length} velas, ${hms(points[0][0])}–${hms(points[points.length-1][0])})`}),
  sv('path',{d,fill:'none',stroke:good?'var(--up)':'var(--down)','stroke-width':1.5,'stroke-linejoin':'round'}));
}
const SORT={inst:p=>p.inst_id,kind:p=>p.kind+p.direction,qty:p=>Number(p.qty),entry:p=>Number(p.avg_entry),mark:p=>Number(p.mark),nominal:p=>Number(p.nominal_now),
 upl:p=>p.unrealized==null?-Infinity:Number(p.unrealized),pct:p=>p.pct==null?-Infinity:Number(p.pct),margin:p=>Number(p.margin||0),protection:p=>p.protection,opened:p=>p.opened_at||''};
function visible(){
 const q=($('okx-pf-search').value||'').toLowerCase(),k=$('okx-pf-kind').value,s=$('okx-pf-side').value,r=$('okx-pf-pnl').value;
 const list=P.positions.filter(p=>(!q||(p.inst_id+' '+(p.name||'')).toLowerCase().includes(q))&&(!k||p.kind===k)&&(!s||p.direction===s)&&(!r||cls(p.unrealized)===r));
 const f=SORT[sortKey]||SORT.opened;return list.sort((a,b)=>{const x=f(a),y=f(b);return (x<y?-1:x>y?1:0)*sortDir;});
}
function renderPositions(){
 const list=visible(),body=$('okx-pf-body');$('okx-pf-count').textContent=`${P.positions.length} / ${t(P.summary.max_positions)}`;
 for(const th of document.querySelectorAll('.okx-pf-table th[data-col]'))th.setAttribute('aria-sort',th.dataset.col===sortKey?(sortDir>0?'ascending':'descending'):'none');
 body.replaceChildren(...list.map(p=>{
  const side=p.direction==='long'?'Largo':'Corto',prot=p.protection==='nativa'?'Nativa en OKX':p.protection==='local'?'Local (solo con este equipo encendido)':p.protection==='pendiente'?'Pendiente':p.protection;
  const ageTxt=p.quote_age_s==null?'sin cotización':`${p.mark_basis} · ${p.quote_source==='websocket'?'WS':'REST'} · ${n(p.quote_age_s,1)} s`;
  const tr=el('tr',{class:'okx-pf-row'+(p.inst_id===selected?' selected':''),tabindex:0,'aria-selected':String(p.inst_id===selected),'data-inst':p.inst_id,
   onclick:()=>select(p.inst_id),onkeydown:e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault&&e.preventDefault();select(p.inst_id);}}},
   el('td',{class:'okx-sym'},el('strong',{text:p.base}),el('small',{text:`${p.name?p.name+' · ':''}${p.inst_id}`}),p.partial?el('span',{class:'chip warn',text:'parcial'}):null),
   el('td',{},el('span',{class:'chip '+(p.direction==='long'?'long':'short'),text:side}),el('small',{text:p.kind==='perpetuo'?'Perpetuo USDT':'Spot'})),
   el('td',{class:'okx-spark-cell'},spark(p.spark,p.direction)),
   el('td',{class:'num'},el('span',{text:`${px(p.qty)} ${p.unit}`}),p.kind==='perpetuo'?el('small',{text:`≈ ${px(Number(p.qty)*Number(p.ct_val))} ${p.base}`}):null),
   el('td',{class:'num',text:px(p.avg_entry)}),
   el('td',{class:'num'+(p.stale?' stale':''),title:'Precio con el que se valora la posición'},el('span',{text:px(p.mark)}),el('small',{text:ageTxt})),
   el('td',{class:'num'},el('span',{text:n(p.nominal_now,2)}),el('small',{text:`entrada ${n(p.nominal_entry,2)}`})),
   el('td',{class:'num '+(p.stale?'stale ':'')+cls(p.unrealized),text:p.unrealized==null?'—':sg(p.unrealized,4)}),
   el('td',{class:'num '+cls(p.pct),title:'Sobre el nominal de entrada',text:p.pct==null?'—':sg(p.pct,2)+' %'}),
   el('td',{class:'num'},el('span',{text:p.kind==='perpetuo'?`${n(p.margin,2)} · ${t(p.lever)}x`:'Contado'}),el('small',{text:p.kind==='perpetuo'?(p.margin_note||'')+(p.liq_px?` · liq. ${px(p.liq_px)}`:''):'sin margen ni apalancamiento'})),
   el('td',{},el('span',{text:`${px(p.stop)} · ${px(p.take)}`}),el('span',{class:'chip '+(p.protection==='nativa'?'pass':'warn'),text:prot})),
   el('td',{text:when(p.opened_at)}));
  return tr;}));
 const empty=$('okx-pf-empty');empty.hidden=list.length>0;
 empty.textContent=P.positions.length?'Ninguna posición coincide con el filtro.':'Sin posiciones abiertas del bot. '+(P.observing?'El bot solo entra cuando se cumplen la señal y todas las restricciones.':'La observación está detenida.');
}
function renderOthers(){
 rows('okx-pf-assets',P.assets,a=>[`${a.ccy}${a.name?' · '+a.name:''}`,px(a.eq),px(a.avail),a.eq_usd==null?'—':n(a.eq_usd,2),Number(a.bot_qty)?px(a.bot_qty):'—',px(a.not_bot_qty),a.note],'Sin saldo recibido de OKX todavía',7);
 rows('okx-okx-positions',P.other_positions,p=>[p.inst_id,p.side==='net'?(Number(p.pos)>0?'Largo':'Corto'):p.side,p.pos,px(p.avg_px),px(p.mark_px),td(sg(p.upl,4),cls(p.upl)),p.margin,p.lever,px(p.liq_px)],'Ninguna: todas las posiciones de perpetuos de la cuenta son del bot (o no hay)',9);
}
function renderOrders(){
 const q=($('okx-orders-filter').value||'').toLowerCase(),m=o=>!q||Object.values(o).join(' ').toLowerCase().includes(q);
 const oc=(P.summary&&P.summary.order_classes)||{},line=(k,v)=>[el('dt',{text:k}),el('dd',{text:v})];
 $('okx-order-classes').replaceChildren(...line('Órdenes del bot (todas)',Object.entries(oc).map(([k,v])=>`${k}: ${v}`).join(' · ')||'—'),
  ...line('Rechazadas por permisos',`${t((P.summary||{}).permission_rejections)} (OKX 50123/50124: nunca existieron en OKX; el instrumento queda bloqueado para nuevas entradas)`));
 rows('okx-orders',P.orders.filter(m),o=>{const [lab,k]=orderClass(o);return [when(o.created_at),o.inst_id,o.purpose==='entry'?'Entrada':o.purpose==='exit'?'Salida':o.purpose,o.side,o.sz,o.px,td(`${lab} (${o.status})`,k),o.acc_fill_sz,o.cl_ord_id,o.reason];},'Sin órdenes',10);
 rows('okx-fills',P.fills.filter(m),f=>[when(Number(f.ts)),f.inst_id,f.side,px(f.fill_px),f.fill_sz,`${t(f.fee)} ${t(f.fee_ccy)}`,({entry:'Entrada',exit:'Salida',exit_native:'Salida nativa (stop/objetivo)'})[f.role]||'Sin asignar (no es del bot)',f.source],'Sin ejecuciones',8);
}
function renderHistory(){
 const sm=P.summary,line=(k,v)=>[el('dt',{text:k}),el('dd',{text:v})],fr=sm.fee_rates||{};
 $('okx-pf-costs').replaceChildren(...line('Resultado del bot',`${sg(sm.bot_result,4)} USDT = realizado ${sg(sm.bot_realized,4)} + no realizado ${sg(sm.bot_unrealized,4)}`),
  ...line('Comisiones pagadas',`${n(sm.fees_paid,4)} USDT · ${Object.entries(sm.fees_by_role||{}).map(([k,v])=>`${({entry:'entradas',exit:'salidas',exit_native:'salidas nativas'})[k]||k}: ${n(v,4)}`).join(' · ')||'—'}`),
  ...line('Tasas taker de la cuenta',Object.entries(fr).map(([k,v])=>`${k==='SWAP'?'Perpetuos':'Spot'} ${(Number(v.rate)*100).toFixed(3)} % (${v.source})`).join(' · ')||'—'),
  ...line('Financiación',sm.funding_note),...line('Atribución',sm.attribution));
 rows('okx-closed',P.closed,p=>[when(p.closed_at),p.inst_id,p.direction==='long'?'Largo':'Corto',px(p.avg_entry),px(p.avg_exit),td(sg(p.realized,4),cls(p.realized)),p.fees,p.close_reason],'Sin posiciones cerradas',8);
}

// ---- big chart: OKX 1 m candles with the bot's real fills and levels ---------------------------------------
function select(inst,user=true){selected=inst;if(user)store('okx-pf-selected',inst);const sl=$('okx-chart-inst');if(sl.value!==inst)sl.value=inst;
 if(P)for(const tr of $('okx-pf-body').children){const id=(tr.dataset&&tr.dataset.inst)||(tr.attrs&&tr.attrs['data-inst']);const on=id===inst;tr.classList.toggle('selected',on);if(tr.setAttribute)tr.setAttribute('aria-selected',String(on));}
 loadChart(inst);}
async function loadChart(inst){chartInst=inst;try{const d=await api(`/api/okx/chart?instId=${encodeURIComponent(inst)}&minutes=240`);if(d.inst_id!==chartInst)return;chartData=d;drawChart();}catch(e){$('okx-chart-note').textContent=e.message;}}
function drawChart(){
 const d=chartData,svg=$('okx-chart');svg.replaceChildren();const bars=d.bars||[];
 const pos=P&&P.positions.find(p=>p.inst_id===d.inst_id);
 $('okx-pf-chart-title').textContent=pos?`${pos.base} · ${pos.kind==='perpetuo'?'Perpetuo':'Spot'} · ${pos.direction==='long'?'Largo':'Corto'}`:d.inst_id;
 $('okx-pf-chart-sub').textContent=pos?`${d.inst_id} · entrada ${px(pos.avg_entry)} · valoración ${px(pos.mark)} (${pos.mark_basis}) · G/P ${sg(pos.unrealized,4)} USDT`:`${d.inst_id} · sin posición abierta del bot`;
 if(bars.length<2){$('okx-chart-note').textContent=`Sin velas guardadas de ${d.inst_id} todavía: llegan cada minuto mientras la observación está activa.`;analysis(d,null,pos);return;}
 const W=640,H=380,Lm=10,R=78,T=12,B=24,lv=d.levels||[],mark=pos&&pos.mark?Number(pos.mark):null;
 const prices=bars.flatMap(b=>[b.high,b.low]).concat(lv.flatMap(x=>[x.stop,x.take,x.entry].filter(Boolean).map(Number)),mark?[mark]:[]);
 const lo=Math.min(...prices),hi=Math.max(...prices),span=hi-lo||hi*0.001||1,X=i=>Lm+(i+0.5)*(W-Lm-R)/bars.length,Y=p=>T+(hi-p)/span*(H-T-B),w=Math.max(1,(W-Lm-R)/bars.length*0.6);
 for(let k=0;k<=4;k++){const p=lo+span*k/4;svg.append(sv('line',{x1:Lm,x2:W-R,y1:Y(p),y2:Y(p),stroke:'currentColor',opacity:.12}),sv('text',{x:W-R+6,y:Y(p)+4,'font-size':10,fill:'currentColor',opacity:.7,text:p.toPrecision(6)}));}
 bars.forEach((b,i)=>{const up=b.close>=b.open,col=up?'var(--up)':'var(--down)';svg.append(sv('line',{x1:X(i),x2:X(i),y1:Y(b.high),y2:Y(b.low),stroke:col}),sv('rect',{x:X(i)-w/2,y:Y(Math.max(b.open,b.close)),width:w,height:Math.max(1,Math.abs(Y(b.open)-Y(b.close))),fill:col}));});
 const line=(p,label,col,dash)=>{if(!p)return;const y=Y(Number(p));svg.append(sv('line',{x1:Lm,x2:W-R,y1:y,y2:y,stroke:col,'stroke-dasharray':dash,'stroke-width':1.2}),sv('text',{x:Lm+4,y:y-4,'font-size':10,fill:col,text:`${label} ${p}`}));};
 for(const x of lv){line(x.entry,'Entrada','var(--blue)','2 3');line(x.stop,'Stop','var(--down)','6 4');line(x.take,'Objetivo','var(--up)','6 4');}
 if(mark){const y=Y(mark);svg.append(sv('line',{x1:W-R-40,x2:W-R,y1:y,y2:y,stroke:'var(--green)','stroke-width':2}),sv('text',{x:W-R+6,y:y-6,'font-size':10,fill:'var(--green)',text:`${pos.stale?'antigua ':''}${px(mark)}`}));}
 const t0=bars[0].open_time,t1=bars[bars.length-1].open_time+60000;
 for(const m of d.markers||[]){const ts=new Date(m.at).getTime();if(ts<t0||ts>t1)continue;const i=Math.min(bars.length-1,Math.floor((ts-t0)/60000)),buy=m.side==='buy';
  svg.append(sv('path',{d:buy?`M${X(i)} ${Y(Number(m.px))+4} l-6 10 h12 z`:`M${X(i)} ${Y(Number(m.px))-4} l-6 -10 h12 z`,fill:buy?'var(--up)':'var(--down)',stroke:'var(--bg)'},sv('title',{text:`${m.role==='entry'?'Entrada':m.role==='exit_native'?'Salida nativa':m.role==='exit'?'Salida':'Ejecución'} ${m.side} ${m.sz} @ ${m.px} · comisión ${m.fee}`})));}
 $('okx-chart-note').textContent=`${d.inst_id} · velas 1 m de OKX (${bars.length}, hasta ${hms(t1-60000)}) · triángulos = ejecuciones reales recibidas de OKX · líneas = entrada, stop y objetivo · marca dorada = última cotización recibida (no se extrapola).`;
 analysis(d,{W,L:Lm,R,T,PH:H-T-B,lo,hi,X,w,t0,t1},pos);
}
// «Análisis del bot»: same bars, same scale and same candle positions as the chart above (see analysis.js).
function analysis(d,g,pos){
 const A=globalThis.PaperAnalysis,svg=$('okx-an-chart');if(!A||!svg)return;
 const fmt=v=>px(v),bars=d.bars||[];
 const v=(S&&S.profile&&S.profile.valid)||{},swap=d.inst_id.endsWith('-SWAP'),q=S&&S.quotes&&S.quotes[d.inst_id],fee=S&&S.fees&&S.fees[swap?'SWAP':'SPOT'];
 const bid=q?Number(q.bid):null,ask=q?Number(q.ask):null,dec=S&&S.decisions&&S.decisions[d.inst_id],PR=A.POLICY_RULES;
 const rate=fee&&fee.rate!=null&&!isNaN(Number(fee.rate))?Math.abs(Number(fee.rate)):null;
 const strategy={market:`OKX DEMO ${swap?'perpetuo':'spot'}`,policyId:(S&&S.policy&&S.policy.id)||'okx-rules-v1',spreadBps:bid&&ask?(ask-bid)/((ask+bid)/2)*1e4:null,
  params:Object.assign({},PR,{stopPct:Number(v.stop_loss_pct),takePct:Number(v.take_profit_pct),maxHold:Number(v.max_hold_minutes),allowShort:swap&&!!(v.swap&&v.swap.allow_short)}),
  extraEntry:[['Cotización','edad ≤ 10 s para entrar',q&&q.age_s!=null?`edad ${q.age_s} s`:'sin cotización recibida',q&&q.age_s!=null?Number(q.age_s)<=10:false],['Autorización','instrumento operable con la clave de OKX DEMO (50123 lo bloquea)','']].concat(swap?[['Apalancamiento',`${t(v.swap&&v.swap.leverage)}× (perfil OKX DEMO)`,'']]:[['Dirección','spot: solo compras (largos)','']]),
  trigger:'stop y objetivo: protección nativa en OKX si existe; si no, local con bid (largos) o ask (cortos)',
  decision:dec?{text:dec.decision,reasons:dec.reasons||[],at:dec.at}:null,
  costRT:rate==null?null:2*rate+2*0.0002,costNote:rate==null?'':`comisión de la cuenta ${(rate*100).toFixed(3)} % por lado (${fee.source||'OKX'}) + 2 pb por lado supuestos`};
 const common={market:'okx',strategy,rules:$('okx-an-rules'),botEma:d.bot_ema&&d.bot_ema.points,svg,left:$('okx-chart'),legend:$('okx-an-legend'),hover:$('okx-an-hover'),note:$('okx-an-note'),sub:$('okx-an-sub'),symbol:d.inst_id,
  policy:{id:(S&&S.policy&&S.policy.id)||'okx-rules-v1',decides:true},candleMinutes:1,oneMinute:true,fmt,axisFmt:v=>v.toPrecision(6),timeLabel:v=>when(v)};
 if(!g){A.render('okx',Object.assign(common,{geom:{W:640,L:10,R:78,T:12,PH:344},candles:[],empty:`Datos insuficientes: sin velas guardadas de ${d.inst_id} todavía.`}));return;}
 const levels=[];for(const x of d.levels||[])for(const[name,v,color,dash]of [['Entrada',x.entry,'var(--blue)','2 3'],['Stop',x.stop,'var(--down)','6 4'],['Objetivo',x.take,'var(--up)','6 4']])if(v)levels.push({name,value:Number(v),color,dash});
 const markers=[];for(const m of d.markers||[]){const ts=new Date(m.at).getTime();if(ts<g.t0||ts>g.t1)continue;const i=Math.min(bars.length-1,Math.floor((ts-g.t0)/60000)),buy=m.side==='buy';
  markers.push({x:g.X(i),price:Number(m.px),up:buy,color:buy?'var(--up)':'var(--down)',title:`${m.role==='entry'?'Entrada':m.role==='exit_native'?'Salida nativa':m.role==='exit'?'Salida':'Ejecución'} ${m.side} ${m.sz} @ ${m.px} · comisión ${m.fee}`});}
 const xTicks=[];for(let k=0;k<=4;k++){const i=Math.min(bars.length-1,Math.round((bars.length-1)*k/4));xTicks.push({x:Math.min(g.X(i),g.W-g.R-40),label:hms(bars[i].open_time)});}
 A.render('okx',Object.assign(common,{geom:{W:g.W,L:g.L,R:g.R,T:g.T,PH:g.PH},lo:g.lo,hi:g.hi,bw:g.w,forming:-1,levels,markers,xTicks,
  last:pos&&pos.mark?Number(pos.mark):null,candles:bars.map((b,i)=>({t:b.open_time,o:Number(b.open),h:Number(b.high),l:Number(b.low),c:Number(b.close),v:b.volume==null?null:Number(b.volume),x:g.X(i)}))}));
}

// ---- Modelo / Cerebro / Históricos / Actividad with the OKX DEMO environment selected -------------------------
function reconLines(r){const line=(k,v)=>[el('dt',{text:k}),el('dd',{text:v})];if(!r)return line('Estado','Sin contraste todavía: pulsa «Contrastar con OKX (solo lectura)» en Cartera.');
 if(r.error)return line('Error',r.error);const o=r.orders||{},f=r.fills||{},p=r.positions||{};
 return [...line('Resultado',`${r.ok?'Coincide con OKX':'Con diferencias'} · ${when(r.at)}${r.cached?' (resultado de hace menos de 30 s)':''}`),
  ...line('Órdenes',`${t(o.verified)} verificadas contra OKX de ${t(o.journal)} en el diario · historial OKX ${t(o.okx_history)} · fuera de la ventana de OKX ${t(o.outside_okx_window)} · diferencias ${(o.issues||[]).length}`),
  ...line('Por estado',Object.entries(o.by_class||{}).filter(([,v])=>v).map(([k,v])=>`${k}: ${v}`).join(' · ')||'—'),
  ...line('Ejecuciones',`${t(f.verified)} de ${t(f.journal)} coinciden (precio, cantidad, comisión y moneda) · solo en OKX ${(f.okx_only||[]).length} · diferencias ${(f.issues||[]).length}`),
  ...line('Posiciones',`${t(p.open_in_journal)} abiertas en el diario · ${t(p.okx_swap_positions)} perpetuos en OKX · diferencias ${(p.issues||[]).length}`),
  ...line('Saldos',(r.currencies||[]).map(c=>`${c.ccy}: cuenta ${t(c.account_eq)} · neto del bot ${t(c.bot_net_from_fills)} · no atribuido ${t(c.not_attributed)}`).join(' | ')||'—'),
  ...line('Atribución',r.attribution||''),
  ...((o.issues||[]).concat(f.issues||[],p.issues||[]).slice(0,8).map((x,i)=>line('Diferencia '+(i+1),JSON.stringify(x))).flat())];}
let lastRecon=null;
function renderEnv(){
 if(!S)return;const line=(k,v)=>[el('dt',{text:k}),el('dd',{text:v})],Ls=S.learning||{},M=S.model||{},la=Ls.last_attempt;
 $('okx-model-stage').textContent=t(Ls.stage);
 $('okx-model-policy').textContent=`Política que decide ahora en OKX DEMO: ${t(M.operating_policy)}. ${t(M.text)}`;
 $('okx-model-summary').replaceChildren(...line('Plataforma','OKX DEMO (cuenta externa, fondos virtuales de OKX); datos en observation-data/okx-demo; modelos okx-demo-mlpcal-…'),
  ...line('Etapa real',t(Ls.stage)),...line('Entrenamiento en marcha',Ls.running?`${Ls.running.market} desde ${when(Ls.running.started_at)}`:'no'),
  ...line('Intentos',`${t(Ls.attempts)} en total · ${t(Ls.completed_trainings)} entrenamiento(s) completo(s) · ${t(Ls.insufficient_attempts)} detenido(s) por datos insuficientes (no cuentan como entrenamiento)`),
  ...line('Último intento',la?`${la.market} · inicio ${when(la.started_at)} · fin ${when(la.finished_at)} · ${la.status} · ${t(la.reason)}`:'ninguno'),
  ...line('Último ciclo / próxima comprobación',`${when(Ls.last_cycle_at)} / ${when(Ls.next_cycle_at)}`),
  ...line('Modelo publicado',Object.entries(M.published||{}).map(([m,v])=>`${m}: ${v||'ninguno'}`).join(' · ')),
  ...line('Criterio de publicación',(Ls.criteria||{}).rule||'—'),...(Ls.error?line('Error',Ls.error):[]));
 rows('okx-model-req',Object.entries(Ls.requirements||{}),([m,r])=>[m==='futures'?'Perpetuos':'Spot',t(r.reason||r.state),`${t(r.symbols)} observados · ${t(r.stored_symbols)} con datos`,
  r.best&&r.best.symbol?`${r.best.symbol}: ${r.best.bars} · ${r.best.days} días`:'—',(r.pending||[]).join(' · ')+' — '+r.note,when(r.next_attempt_at)],'Sin datos',6);
 rows('okx-model-versions',M.versions||[],v=>[v.market,v.version,td(v.status,v.status==='publicado'?'pass':''),when(v.at),t(v.reason)],'Todavía no hay candidatos OKX: ningún entrenamiento OKX ha llegado a completarse',5);
 $('okx-brain-badge').textContent=M.neural_in_control?'Neuronal':'Reglas';
 $('okx-brain-info').replaceChildren(...line('Plataforma','OKX DEMO'),...line('Política operativa',`${t(M.operating_policy)} — ${t(M.operating_text)}`),
  ...line('Modelo neuronal OKX',Object.values(M.published||{}).some(Boolean)?Object.entries(M.published).filter(([,v])=>v).map(([m,v])=>`${m}: ${v} (publicado, no seleccionado para operar)`).join(' · '):'No existe modelo neuronal OKX publicado'),
  ...line('Cerebro 3D mostrado','Modelo cripto MEXC: antecedente de la simulación local; no controla OKX'));
 const closed=(S.closed_positions||[]).filter(p=>p.status==='closed');
 $('okx-history-count').textContent=String(closed.length);
 $('okx-history-note').textContent='Posiciones del bot cerradas en la cuenta OKX DEMO (últimas 50), calculadas con las ejecuciones recibidas de OKX. Las entradas rechazadas o sin ejecución no aparecen aquí: ver Cartera → Órdenes. Los fondos iniciales de la demo no se atribuyen al bot.';
 rows('okx-history-rows',closed,p=>[when(p.closed_at),p.inst_id,p.direction==='long'?'Largo':'Corto',px(p.avg_entry),px(p.avg_exit),td(sg(p.realized,4),cls(p.realized)),p.fees,p.close_reason],'Sin posiciones cerradas en OKX DEMO',8);
 $('okx-history-recon').replaceChildren(...reconLines(lastRecon||S.last_reconcile));
 $('okx-activity').replaceChildren(...(S.recent||[]).map(e=>{const a=el('article');a.append(el('time',{text:when(e.at)+' · OKX DEMO'}),el('p',{text:e.kind+' · '+(typeof e.detail==='string'?e.detail:JSON.stringify(e.detail))}));return a;}));
 if(!(S.recent||[]).length)$('okx-activity').append(el('p',{class:'fine',text:'Sin eventos en el diario OKX DEMO.'}));
}
async function reconcile(){const b=$('okx-reconcile');if(b.disabled)return;b.disabled=true;$('okx-reconcile-out').replaceChildren(el('dt',{text:'Contraste'}),el('dd',{text:'Consultando OKX por GET…'}));
 try{lastRecon=await api('/api/okx/reconcile');}catch(e){lastRecon={error:e.message};}finally{b.disabled=false;}
 $('okx-reconcile-out').replaceChildren(...reconLines(lastRecon));}

// ---- actions (Mercado only)-------------------------------------------------------------------------------------
async function post(path,body,msg){if(busy)return null;busy=true;$('okx-result').textContent=msg||'Enviando…';
 try{const r=await api(path,'POST',body);if(r.state){S=r.state;render();}$('okx-result').textContent='Hecho.';return r;}catch(e){$('okx-result').textContent=e.message;return null;}finally{busy=false;if(view==='market')loopState();}}
function ask(title,text,action){$('okx-confirm-title').textContent=title;$('okx-confirm-text').textContent=text;pending=action;const d=$('okx-confirm');if(d.showModal)d.showModal();else d.setAttribute('open','');}
function bind(){
 for(const b of document.querySelectorAll('button[data-env]'))b.addEventListener('click',()=>setEnv(b.dataset.env));
 for(const b of document.querySelectorAll('[data-goto]'))b.addEventListener('click',()=>{const target=b.dataset.goto;if(target==='market')setEnv('okx');const nav=document.querySelector(`nav [data-view="${target}"]`);if(nav)nav.click();});
 $('okx-cred-form').addEventListener('submit',async ev=>{ev.preventDefault();const f=ev.target,body={api_key:f.api_key.value,secret:f.secret.value,passphrase:f.passphrase.value};
  f.reset();const r=await post('/api/okx/credentials',body,'Guardando la clave cifrada…');for(const k in body)body[k]='';if(r)$('okx-result').textContent='Clave guardada y cifrada. Ahora pulsa «Comprobar conexión y requisitos».';});
 $('okx-cred-delete').addEventListener('click',()=>ask('Borrar clave guardada','Se borra la clave DEMO cifrada de este equipo. Para volver a conectar tendrás que pegarla de nuevo.',()=>post('/api/okx/credentials',{action:'delete'})));
 $('okx-check').addEventListener('click',()=>post('/api/okx/check',{},'Comprobando con OKX DEMO (puede tardar unos segundos)…'));
 $('okx-observe').addEventListener('click',()=>{if(S&&S.observing){if(S.positions.length)ask('Detener observación','Hay posiciones del bot abiertas. Sin observación solo las protege el stop/objetivo nativo de OKX; las salidas por tiempo o reversión se detienen.',()=>post('/api/okx/control',{action:'observe_stop',confirm:true}));else post('/api/okx/control',{action:'observe_stop'});}else post('/api/okx/control',{action:'observe_start'});});
 $('okx-trade').addEventListener('click',()=>{const v=(S&&S.profile.valid)||{};ask('Iniciar operaciones demo',`El bot enviará órdenes reales a tu cuenta OKX DEMO (fondos virtuales de OKX) las 24 horas mientras la sesión siga activa: hasta ${v.per_entry_usd} USDT por entrada (nominal + comisión), máximo ${v.max_open_positions} posiciones, stop ${(Number(v.stop_loss_pct)*100).toFixed(2)} %. Política: reglas experimentales ${S.policy.id}, no validadas en OKX. Solo entra cuando se cumplen las señales y las restricciones.`,()=>post('/api/okx/control',{action:'trade_start',confirm:true}));});
 $('okx-pause').addEventListener('click',()=>post('/api/okx/control',{action:'trade_pause'}));
 $('okx-recheck').addEventListener('click',()=>ask('Volver a comprobar permisos','Úsalo después de ampliar las criptomonedas de la clave en OKX Demo. No se envía ninguna orden ahora: cada instrumento bloqueado se intentará una sola vez cuando la estrategia dé una señal con las operaciones iniciadas. Si OKX vuelve a rechazarlo, queda bloqueado otra vez.',()=>post('/api/okx/control',{action:'recheck_permissions'},'Marcando instrumentos para volver a comprobar…')));
 $('okx-reconcile').addEventListener('click',reconcile);
 $('okx-close-all').addEventListener('click',()=>ask('Cerrar posiciones del bot','Se pausan las entradas y se envían órdenes de cierre (IOC) para todas las posiciones abiertas por el bot en OKX DEMO. Las posiciones que no abrió el bot no se tocan.',()=>post('/api/okx/control',{action:'close_all',confirm:true})));
 $('okx-confirm-no').addEventListener('click',()=>{pending=null;$('okx-confirm').close();});
 $('okx-confirm-yes').addEventListener('click',()=>{const a=pending;pending=null;$('okx-confirm').close();if(a)a();});
 const uf=$('okx-universe-form');
 uf.addEventListener('input',()=>{uf.dataset.dirty='1';});
 uf.addEventListener('submit',async ev=>{ev.preventDefault();const f=ev.target,u={spot:Number(f.elements.spot.value),swap:Number(f.elements.swap.value),refresh_minutes:Number(f.elements.refresh_minutes.value)};
  const r=await post('/api/okx/universe',{universe:u},'Guardando ajustes del universo…');if(r){delete uf.dataset.dirty;$('okx-result').textContent=`Universo guardado: ${u.spot} spot, ${u.swap} perpetuos, cada ${u.refresh_minutes} min. Se aplica en el próximo ciclo (no abre ni cierra operaciones).`;}});
 $('okx-discard-filter').addEventListener('input',()=>{if(S)renderUniverse();});
 // Cartera: read-only interactions
 $('okx-chart-inst').addEventListener('change',e=>select(e.target.value));
 for(const id of ['okx-pf-search','okx-pf-kind','okx-pf-side','okx-pf-pnl'])$(id).addEventListener('input',()=>{if(P)renderPositions();});
 for(const id of ['okx-pf-kind','okx-pf-side','okx-pf-pnl'])$(id).addEventListener('change',()=>{if(P)renderPositions();});
 $('okx-orders-filter').addEventListener('input',()=>{if(P)renderOrders();});
 for(const b of document.querySelectorAll('.okx-sort'))b.addEventListener('click',()=>{const k=b.dataset.sort;sortDir=k===sortKey?-sortDir:-1;sortKey=k;store('okx-pf-sort',`${sortKey}:${sortDir}`);if(P)renderPositions();});
 const saved=store('okx-pf-sort');if(saved&&saved.includes(':')){const [k,d]=saved.split(':');if(SORT[k]){sortKey=k;sortDir=Number(d)>0?1:-1;}}
 if(typeof document.addEventListener==='function')document.addEventListener('visibilitychange',schedule);
}
globalThis.PaperOkx={
 setView(name){if(!bound){bound=true;bind();setEnv(store('paper-env')||'mexc',false);}view=name;
  if(name==='market'&&env==='okx')$('page-title').textContent='Centro de operaciones · OKX DEMO';schedule();},
 clear(){S=null;P=null;L=null;offline=null;stop();chartData=null;chartInst='';
  for(const id of ['okx-mini','okx-cap','okx-limits','okx-observed','okx-discarded','okx-decisions','okx-data','okx-quotes','okx-learning','okx-profile','okx-diffs','okx-check-steps','okx-blockers','okx-chart',
   'okx-pf-tiles','okx-pf-body','okx-pf-assets','okx-okx-positions','okx-orders','okx-fills','okx-closed','okx-pf-costs',
   'okx-check-sections','okx-gap','okx-auth-tiles','okx-auth-blocked','okx-order-classes','okx-reconcile-out','okx-model-summary','okx-model-req',
   'okx-model-versions','okx-brain-info','okx-history-rows','okx-history-recon','okx-activity'])$(id).replaceChildren();globalThis.PaperAnalysis?.clear('okx');lastRecon=null;
  $('okx-result').textContent='';const f=$('okx-cred-form');if(f)f.reset();},
 _debug:()=>({view,env,timers:Object.assign({},timers),sortKey,sortDir,selected})
};
})();
