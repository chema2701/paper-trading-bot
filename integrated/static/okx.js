'use strict';
// External OKX DEMO account (OKX virtual funds) inside Mercado. Every figure comes from /api/okx/state (OKX answers);
// nothing is computed as if it were an execution. Credentials are typed once, sent to the local server and cleared;
// they are never displayed or read back.
(()=>{
const NS='http://www.w3.org/2000/svg';
let S=null,timer=null,visible=false,env='mexc',busy=false,chartInst='',chartAt=0,pending=null;
const t=v=>v==null||v===''?'—':String(v);
const n=(v,d=2)=>v==null||v===''||isNaN(Number(v))?'—':Number(v).toLocaleString('es-MX',{minimumFractionDigits:d,maximumFractionDigits:d});
const sg=(v,d=2)=>v==null||v===''?'—':(Number(v)>0?'+':'')+n(v,d);
const cls=v=>v==null||Number(v)===0?'neutral':Number(v)>0?'pos':'neg';
const when=v=>{if(!v)return '—';const d=new Date(typeof v==='number'?v:v);return isNaN(d)?String(v):d.toLocaleString('es-MX',{timeZone:'America/Mexico_City',hour12:false});};
const el=(tag,attrs,...kids)=>{const e=document.createElement(tag);for(const[k,v]of Object.entries(attrs||{})){if(k==='text')e.textContent=v;else if(k.startsWith('on'))e.addEventListener(k.slice(2),v);else if(v!==false&&v!=null)e.setAttribute(k,v===true?'':v);}for(const c of kids)if(c!=null)e.append(c);return e;};
const sv=(tag,attrs,...kids)=>{const e=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs||{}))if(k==='text')e.textContent=v;else if(v!=null)e.setAttribute(k,String(v));for(const c of kids)if(c!=null)e.append(c);return e;};
const td=(v,c)=>el('td',{text:t(v),class:c||false});
function rows(id,list,cells,empty,cols){$(id).replaceChildren(...(list&&list.length?list.map(x=>{const tr=el('tr');for(const c of cells(x))tr.append(c instanceof Node?c:td(c));return tr;}):[el('tr',{},el('td',{colspan:cols,text:empty}))]));}
const PHASE={sin_clave:'Sin clave demo',sin_comprobar:'Pendiente de comprobación',lista:'Lista para observar',observando:'Observando · sin operar',operando:'Operando en OKX DEMO'};

// ---- environment switch (view only: both environments keep running) -------------------------------------
function setEnv(name,save=true){env=name==='okx'?'okx':'mexc';const view=$('view-market');view.dataset.env=env;$('okx-demo').hidden=env!=='okx';
 for(const b of document.querySelectorAll('[data-env]'))if(b.tagName==='BUTTON'){const on=b.dataset.env===env;b.classList.toggle('selected',on);b.setAttribute('aria-selected',String(on));}
 if(visible)$('page-title').textContent=env==='okx'?'Centro de operaciones · OKX DEMO':'Centro de operaciones MEXC';
 if(save){try{localStorage.setItem('paper-env',env);}catch(_){}}
 clearTimeout(timer);if(visible&&env==='okx')refresh();}

// ---- rendering -------------------------------------------------------------------------------------------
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
 const ch=S.check;$('okx-check-at').textContent=ch?(ch.passed?'Aprobada':'Con fallos')+' · '+when(ch.at)+(S.check_valid||!ch.passed?'':' · caducada'):'Sin comprobar';
 $('okx-check-at').classList.toggle('on',!!(ch&&ch.passed&&S.check_valid));
 $('okx-check-steps').replaceChildren(...(ch?ch.steps:[]).map(s=>el('li',{class:s.ok?'pass':s.required?'fail':'warn'},el('b',{text:(s.ok?'✓ ':s.required?'✗ ':'! ')+s.name}),el('span',{text:' — '+s.detail}))));
 renderAccount();renderPositions();renderTables();renderDecisions();renderData();renderProfile();
 $('okx-offline').textContent=S.closed_computer;$('okx-separation').textContent=S.separation;
 const insts=[...new Set([...S.positions.map(p=>p.inst_id),...(S.universe.swap||[]),...(S.universe.spot||[])])],sl=$('okx-chart-inst'),key=insts.join(',');
 if(sl.dataset.key!==key){const keep=sl.value;sl.dataset.key=key;sl.replaceChildren(...insts.map(i=>el('option',{value:i,text:i})));if(insts.includes(keep))sl.value=keep;}
 if(sl.value&&(sl.value!==chartInst||Date.now()-chartAt>30000))loadChart(sl.value);
}
function tile(label,value,sub,klass){return el('div',{class:'mx-tile'},el('span',{text:label}),el('strong',{text:value,class:klass||false}),el('small',{text:sub||''}));}
function renderAccount(){
 const a=S.account,u=a.usdt,pos=S.positions,unreal=pos.reduce((s,p)=>s+Number(p.unrealized||0),0),closed=S.closed_positions.filter(p=>p.status==='closed');
 const realized=closed.reduce((s,p)=>s+Number(p.realized||0),0),fees=[...pos,...closed].reduce((s,p)=>s+Number(p.fees||0),0);
 $('okx-tiles').replaceChildren(tile('Patrimonio total',a.total_eq?n(a.total_eq)+' USD':'—','Dato de OKX (cuenta demo)'),
  tile('USDT disponible',u?n(u.avail):'—',u?`Patrimonio USDT ${n(u.eq)}`:'Sin datos todavía'),
  tile('No realizado (bot)',sg(unreal,4),`${pos.length} posiciones abiertas`,cls(unreal)),
  tile('Realizado (bot)',sg(realized,4),`${closed.length} posiciones cerradas · incluye comisiones`,cls(realized)),
  tile('Comisiones pagadas',n(fees,4),'Según las ejecuciones de OKX'),
  tile('Comisión taker',S.fees.SPOT?`${(Number(S.fees.SPOT.rate)*100).toFixed(3)} %`:'—',`Spot · perpetuos ${S.fees.SWAP?(Number(S.fees.SWAP.rate)*100).toFixed(3)+' %':'—'} · ${(S.fees.SPOT||S.fees.SWAP||{}).source||'sin datos'}`));
 const cfg=a.config;$('okx-account-note').textContent=(cfg?`Modo de cuenta ${({'1':'Spot','2':'Futuros','3':'Margen multimoneda','4':'Margen de cartera'})[cfg.acctLv]||cfg.acctLv} · posiciones ${cfg.posMode==='long_short_mode'?'largo/corto':'netas'} · permisos ${t(cfg.perm)}. `:'')+a.source+'.';
}
function renderPositions(){
 $('okx-pos-count').textContent=String(S.positions.length);
 rows('okx-positions',S.positions,p=>[p.inst_id,p.direction==='long'?'Largo':'Corto',p.qty,p.avg_entry,p.mark,td(sg(p.unrealized,4),cls(p.unrealized)),`${t(p.stop)} / ${t(p.take)}`,
  td(p.protection==='nativa'?'Nativa en OKX':p.protection==='local'?'Local (solo con este equipo encendido)':p.protection,p.protection==='nativa'?'pass':'warn'),when(p.opened_at)],'Sin posiciones del bot',9);
 rows('okx-okx-positions',S.okx_positions,p=>[p.instId,p.posSide==='net'?(Number(p.pos)>0?'Largo':'Corto'):p.posSide,p.pos,p.avgPx,p.markPx,td(sg(p.upl,4),cls(p.upl)),p.margin||p.imr,p.lever,p.liqPx],'Sin posiciones en perpetuos',9);
}
function renderTables(){
 rows('okx-orders',S.orders,o=>[when(o.created_at),o.inst_id,o.purpose==='entry'?'Entrada':o.purpose==='exit'?'Salida':o.purpose,o.side,o.sz,o.px,td(o.status,o.status==='filled'?'pass':['rejected','not_received'].includes(o.status)?'fail':o.status==='uncertain'?'warn':''),o.acc_fill_sz,o.cl_ord_id,o.reason],'Sin órdenes',10);
 rows('okx-fills',S.fills,f=>[when(Number(f.ts)),f.inst_id,f.side,f.fill_px,f.fill_sz,`${t(f.fee)} ${t(f.fee_ccy)}`,({entry:'Entrada',exit:'Salida',exit_native:'Salida nativa (stop/objetivo)'})[f.role]||'Sin asignar',f.source],'Sin ejecuciones',8);
 rows('okx-closed',S.closed_positions,p=>[when(p.closed_at),p.inst_id,p.direction==='long'?'Largo':'Corto',p.avg_entry,p.avg_exit,td(sg(p.realized,4),cls(p.realized)),p.fees,p.close_reason],'Sin posiciones cerradas',8);
}
function renderDecisions(){
 $('okx-policy').textContent=S.policy.id;$('okx-policy-text').textContent=S.policy.text+' '+S.policy.neural;
 const list=Object.entries(S.decisions).map(([k,v])=>Object.assign({inst:k},v));
 rows('okx-decisions',list,d=>[d.inst==='_session'?'Sesión':d.inst,td(d.decision,d.decision==='entrada enviada'?'pass':d.decision==='descartada'||d.decision==='error'?'fail':''),(d.reasons||[]).join(' · '),when(d.at)],
  S.trading?'Esperando la primera vela cerrada':'Las decisiones se calculan al iniciar operaciones demo',4);
}
function renderData(){
 const line=(k,v)=>[el('dt',{text:k}),el('dd',{text:v})];const st=S.streams;
 const ws=k=>st[k]?`${st[k].connected?'conectado':'desconectado'}${st[k].logged_in?' e identificado':''} · ${st[k].messages_per_minute} mensajes/min · último hace ${t(st[k].last_message_age_s)} s · reconexiones ${st[k].reconnects}${st[k].error?' · '+st[k].error:''}`:'sin iniciar';
 $('okx-data').replaceChildren(...line('Frecuencia',S.data.frequency),...line('WebSocket público',ws('public')),...line('WebSocket privado',ws('private')),
  ...line('Universo',`${(S.universe.spot||[]).length} spot · ${(S.universe.swap||[]).length} perpetuos · actualizado ${when(S.universe.refreshed_at)}${S.universe.error?' · '+S.universe.error:''}`),
  ...line('Velas recibidas',Object.entries(S.data.bars_received).map(([k,v])=>`${k}: ${v}`).join(' · ')||'—'),
  ...line('Mantenimiento OKX',S.system.ongoing&&S.system.ongoing.length?S.system.ongoing.map(x=>x.title).join('; '):`ninguno en curso (comprobado ${when(S.system.checked_at)})`));
 const q=Object.entries(S.quotes);rows('okx-quotes',q,([k,v])=>v?[k,v.bid,v.ask,v.source==='websocket'?'WebSocket':'REST',td(`${t(v.age_s)} s`,Number(v.age_s)>10?'warn':'')]:[k,'—','—','—','sin dato'],'Sin cotizaciones (observación detenida)',5);
 const L=S.learning||{};const fresh=L.fresh_bars||{};
 $('okx-learning').replaceChildren(...line('Estado',t(L.phase)+(L.wait_reason?' · '+L.wait_reason:'')),
  ...line('Entrenamiento en marcha',L.running?`sí: ${L.running.market} desde ${when(L.running.started_at)}`:'no'),
  ...line('Datos nuevos para la próxima prueba',Object.entries(fresh).map(([m,v])=>`${m}: ${v.bars}/${v.needed} barras`).join(' · ')||'—'),
  ...line('Modelos OKX publicados',Object.entries((L.registry||{}).published||{}).map(([m,v])=>`${m}: ${v}`).join(' · ')||'ninguno: se usan reglas experimentales'),
  ...line('Criterio de publicación',(L.criteria||{}).rule||'—'));
}
function renderProfile(){
 const p=S.profile,v=p.valid||{},line=(k,x)=>[el('dt',{text:k}),el('dd',{text:x})];
 $('okx-profile').replaceChildren(...line('Archivo',t(p.path)+(p.created?' (creado desde el perfil MEXC)':'')),...(p.error?line('Error',p.error):[]),
  ...line('Presupuesto por entrada',`${t(v.per_entry_usd)} USDT = exposición nominal + comisión estimada de entrada`),
  ...line('Posiciones simultáneas',`${t(v.max_open_positions)} (solo OKX DEMO)`),...line('Stop / objetivo',`${(Number(v.stop_loss_pct)*100).toFixed(2)} % / ${(Number(v.take_profit_pct)*100).toFixed(2)} %`),
  ...line('Tiempo máximo',`${t(v.max_hold_minutes)} min`),...line('Límite diario',v.daily_loss_limit_enabled?`${v.max_daily_loss} USDT`:'desactivado'),
  ...line('Perpetuos',v.swap?`${v.swap.enabled?'activos':'inactivos'} · apalancamiento ${v.swap.leverage}x (solo margen) · cortos ${v.swap.allow_short?'sí':'no'}`:'—'),
  ...line('Spot',v.spot?(v.spot.enabled?'activo (solo largos)':'inactivo'):'—'));
 rows('okx-diffs',p.differences||[],d=>[d.field,d.mexc,d.okx],'—',3);
}

// ---- chart: OKX 1m candles with the bot's real fills and levels ------------------------------------------
async function loadChart(inst){chartInst=inst;chartAt=Date.now();try{draw(await api(`/api/okx/chart?instId=${encodeURIComponent(inst)}&minutes=240`));}catch(e){$('okx-chart-note').textContent=e.message;}}
function draw(d){
 const svg=$('okx-chart');svg.replaceChildren();const bars=d.bars||[];
 if(bars.length<2){$('okx-chart-note').textContent=`Sin velas guardadas de ${d.inst_id} todavía: llegan cada minuto mientras la observación está activa.`;return;}
 const W=900,H=360,L=10,R=70,T=12,B=24,lv=d.levels||[],prices=bars.flatMap(b=>[b.high,b.low]).concat(lv.flatMap(x=>[x.stop,x.take,x.entry].filter(Boolean).map(Number)));
 const lo=Math.min(...prices),hi=Math.max(...prices),span=hi-lo||hi*0.001||1,X=i=>L+(i+0.5)*(W-L-R)/bars.length,Y=p=>T+(hi-p)/span*(H-T-B),w=Math.max(1,(W-L-R)/bars.length*0.6);
 for(let k=0;k<=4;k++){const p=lo+span*k/4;svg.append(sv('line',{x1:L,x2:W-R,y1:Y(p),y2:Y(p),stroke:'currentColor',opacity:.12}),sv('text',{x:W-R+6,y:Y(p)+4,'font-size':10,fill:'currentColor',opacity:.7,text:p.toPrecision(6)}));}
 bars.forEach((b,i)=>{const up=b.close>=b.open,col=up?'var(--up)':'var(--down)';svg.append(sv('line',{x1:X(i),x2:X(i),y1:Y(b.high),y2:Y(b.low),stroke:col}),sv('rect',{x:X(i)-w/2,y:Y(Math.max(b.open,b.close)),width:w,height:Math.max(1,Math.abs(Y(b.open)-Y(b.close))),fill:col}));});
 const line=(p,label,col,dash)=>{if(!p)return;const y=Y(Number(p));svg.append(sv('line',{x1:L,x2:W-R,y1:y,y2:y,stroke:col,'stroke-dasharray':dash,'stroke-width':1.2}),sv('text',{x:L+4,y:y-4,'font-size':10,fill:col,text:`${label} ${p}`}));};
 for(const x of lv){line(x.entry,'Entrada','var(--blue)','2 3');line(x.stop,'Stop','var(--down)','6 4');line(x.take,'Objetivo','var(--up)','6 4');}
 const t0=bars[0].open_time,t1=bars[bars.length-1].open_time+60000;
 for(const m of d.markers||[]){const ts=new Date(m.at).getTime();if(ts<t0||ts>t1)continue;const i=Math.min(bars.length-1,Math.floor((ts-t0)/60000)),buy=m.side==='buy';
  svg.append(sv('path',{d:buy?`M${X(i)} ${Y(Number(m.px))+4} l-6 10 h12 z`:`M${X(i)} ${Y(Number(m.px))-4} l-6 -10 h12 z`,fill:buy?'var(--up)':'var(--down)',stroke:'var(--bg)'},sv('title',{text:`${m.role==='entry'?'Entrada':m.role==='exit_native'?'Salida nativa':m.role==='exit'?'Salida':'Ejecución'} ${m.side} ${m.sz} @ ${m.px} · comisión ${m.fee}`})));}
 $('okx-chart-note').textContent=`${d.inst_id} · velas 1 m de OKX (${bars.length}) · triángulos = ejecuciones reales recibidas de OKX · líneas = entrada, stop y objetivo de la posición abierta.`;
}

// ---- actions ---------------------------------------------------------------------------------------------
async function post(path,body,msg){if(busy)return null;busy=true;$('okx-result').textContent=msg||'Enviando…';
 try{const r=await api(path,'POST',body);if(r.state)S=r.state;$('okx-result').textContent='Hecho.';return r;}catch(e){$('okx-result').textContent=e.message;return null;}finally{busy=false;refresh(true);}}
function ask(title,text,action){$('okx-confirm-title').textContent=title;$('okx-confirm-text').textContent=text;pending=action;const d=$('okx-confirm');if(d.showModal)d.showModal();else d.setAttribute('open','');}
function bind(){
 for(const b of document.querySelectorAll('button[data-env]'))b.addEventListener('click',()=>setEnv(b.dataset.env));
 $('okx-cred-form').addEventListener('submit',async ev=>{ev.preventDefault();const f=ev.target,body={api_key:f.api_key.value,secret:f.secret.value,passphrase:f.passphrase.value};
  f.reset();const r=await post('/api/okx/credentials',body,'Guardando la clave cifrada…');for(const k in body)body[k]='';if(r)$('okx-result').textContent='Clave guardada y cifrada. Ahora pulsa «Comprobar conexión y requisitos».';});
 $('okx-cred-delete').addEventListener('click',()=>ask('Borrar clave guardada','Se borra la clave DEMO cifrada de este equipo. Para volver a conectar tendrás que pegarla de nuevo.',()=>post('/api/okx/credentials',{action:'delete'})));
 $('okx-check').addEventListener('click',()=>post('/api/okx/check',{},'Comprobando con OKX DEMO (puede tardar unos segundos)…'));
 $('okx-observe').addEventListener('click',()=>{if(S&&S.observing){if(S.positions.length)ask('Detener observación','Hay posiciones del bot abiertas. Sin observación solo las protege el stop/objetivo nativo de OKX; las salidas por tiempo o reversión se detienen.',()=>post('/api/okx/control',{action:'observe_stop',confirm:true}));else post('/api/okx/control',{action:'observe_stop'});}else post('/api/okx/control',{action:'observe_start'});});
 $('okx-trade').addEventListener('click',()=>{const v=(S&&S.profile.valid)||{};ask('Iniciar operaciones demo',`El bot enviará órdenes reales a tu cuenta OKX DEMO (fondos virtuales de OKX) las 24 horas mientras la sesión siga activa: hasta ${v.per_entry_usd} USDT por entrada (nominal + comisión), máximo ${v.max_open_positions} posiciones, stop ${(Number(v.stop_loss_pct)*100).toFixed(2)} %. Política: reglas experimentales ${S.policy.id}, no validadas en OKX. Solo entra cuando se cumplen las señales y las restricciones.`,()=>post('/api/okx/control',{action:'trade_start',confirm:true}));});
 $('okx-pause').addEventListener('click',()=>post('/api/okx/control',{action:'trade_pause'}));
 $('okx-close-all').addEventListener('click',()=>ask('Cerrar posiciones del bot','Se pausan las entradas y se envían órdenes de cierre (IOC) para todas las posiciones abiertas por el bot en OKX DEMO. Las posiciones que no abrió el bot no se tocan.',()=>post('/api/okx/control',{action:'close_all',confirm:true})));
 $('okx-confirm-no').addEventListener('click',()=>{pending=null;$('okx-confirm').close();});
 $('okx-confirm-yes').addEventListener('click',()=>{const a=pending;pending=null;$('okx-confirm').close();if(a)a();});
 $('okx-chart-inst').addEventListener('change',e=>loadChart(e.target.value));
}
async function refresh(once){clearTimeout(timer);if(!visible||env!=='okx')return;
 try{S=await api('/api/okx/state');render();}catch(e){$('okx-phase').textContent='No disponible';$('okx-result').textContent=e.message;}
 if(!once)timer=setTimeout(refresh,3000);else timer=setTimeout(refresh,3000);}
let bound=false;
globalThis.PaperOkx={
 setView(name){if(!bound){bound=true;bind();let saved='mexc';try{saved=localStorage.getItem('paper-env')||'mexc';}catch(_){}setEnv(saved,false);}visible=name==='market';clearTimeout(timer);if(visible&&env==='okx'){$('page-title').textContent='Centro de operaciones · OKX DEMO';refresh();}},
 clear(){S=null;clearTimeout(timer);for(const id of ['okx-tiles','okx-positions','okx-okx-positions','okx-orders','okx-fills','okx-closed','okx-decisions','okx-data','okx-quotes','okx-learning','okx-profile','okx-diffs','okx-check-steps','okx-blockers','okx-chart'])$(id).replaceChildren();
  $('okx-result').textContent='';const f=$('okx-cred-form');if(f)f.reset();}
};
})();
