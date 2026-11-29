'use strict';
// Phone alerts of the MEXC simulation (Estado → «Alertas al teléfono»). Every figure comes from /api/alerts/state.
// The only POSTs are the explicit buttons of this card. Secrets loaded here (service account) are sent once to the
// local server, which encrypts them with DPAPI and never returns them.
(()=>{
const el=id=>document.getElementById(id);
let S=null,timer=0,busy=false;
const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const when=v=>{if(!v)return '—';const d=new Date(v);return isNaN(d)?String(v):d.toLocaleString('es-MX',{timeZone:'America/Mexico_City',hour12:false});};
const KIND={opportunity:'Oportunidad',sim_entry:'Entrada simulada',sim_exit:'Salida simulada',risk:'Aviso de riesgo',test:'Prueba',pairing:'Vinculación',revoked:'Revocación',remote_access:'Acceso remoto'};
function visible(){const v=el('view-status');return v&&!v.hidden&&typeof csrf!=='undefined'&&csrf;}
async function load(){clearTimeout(timer);if(!visible()){timer=setTimeout(load,800);return;}
 try{S=await api('/api/alerts/state');render();}catch(e){el('al-status').textContent='Alertas no disponibles: '+(e.message||e);}
 finally{timer=setTimeout(load,S&&S.pairing?2000:6000);}}
function render(){const s=S.settings;el('al-enabled').checked=!!s.enabled;el('al-opps').checked=!!s.opportunities;el('al-sim').checked=!!s.simulated;
 el('al-spot').checked=s.markets.spot!==false;el('al-fut').checked=s.markets.futures!==false;el('al-lock').checked=!!s.lockscreen_details;
 const f=S.firebase;el('al-fb').innerHTML=`<dt>App Android (google-services.json)</dt><dd>${f.client?'Cargada · proyecto '+esc(f.project_id):'<span class="fail">Falta</span>'}</dd>`+
  `<dt>Credencial del servidor FCM</dt><dd>${f.server_credential?'Guardada cifrada (DPAPI) · '+esc(f.client_email):'<span class="fail">Falta</span>'}</dd>`;
 el('al-del-cred').hidden=!f.server_credential;
 const active=S.devices.filter(d=>!d.revoked_at);
 el('al-status').textContent=!s.enabled?'Alertas DESACTIVADAS: no se evalúan oportunidades ni se avisa de la simulación.':
  !f.server_credential||!f.client?'Activadas, pero falta configurar Firebase: se registran sin enviarse.':
  !active.length?'Activadas, sin teléfono vinculado: se registran sin enviarse.':`Activadas · ${active.length} teléfono(s) vinculado(s).`;
 el('al-pair').hidden=!S.pairing;if(S.pairing){el('al-code').textContent=S.pairing.code.replace(/(\d{3})(\d{3})/,'$1 $2');el('al-code-exp').textContent='Caduca '+when(S.pairing.expires_at);}
 el('al-devices').innerHTML=S.devices.length?S.devices.map(d=>`<tr><td>${esc(d.name)}<br><small>${esc(d.model)} · ${esc(d.id)}</small></td><td>${d.revoked_at?'<span class="fail">Revocado '+when(d.revoked_at)+'</span>':'Activo desde '+when(d.paired_at)}</td>`+
  `<td>${when(d.last_ok_at)}${d.last_error?'<br><small class="fail">'+esc(d.last_error)+'</small>':''}</td><td>${when(d.last_ack_at)}</td><td>${d.revoked_at?'':`<button class="danger" data-revoke="${esc(d.id)}">Revocar</button>`}</td></tr>`).join(''):
  '<tr><td colspan="5">Ningún teléfono vinculado.</td></tr>';
 el('al-recent').innerHTML=S.recent.length?S.recent.map(a=>`<tr><td>${when(a.created_at)}</td><td>${esc(KIND[a.kind]||a.kind)}${a.test?' <small>(prueba)</small>':''}</td>`+
  `<td>${esc(a.headline||a.instrument||a.title||'')}<br><small>${esc(a.instrument&&a.headline?a.instrument:'')} ${esc(a.action_text||'')}${a.policy?' · '+esc(a.policy):''}${a.relevance&&a.relevance.category?' · '+esc((CAT[a.relevance.category]||[0,a.relevance.category])[1]):''}</small></td><td>${esc(a.status)}${a.deliveries.map(d=>`<br><small>${esc(d.device)}: ${esc(d.status)}${d.acked_at?' · recibida '+when(d.acked_at):''}${d.error?' · '+esc(d.error):''}</small>`).join('')}</td></tr>`).join(''):
  '<tr><td colspan="4">Sin alertas registradas.</td></tr>';
 const ev=Object.entries(S.evaluation||{}).map(([m,e])=>`${m}: ${e.signals} señal(es), ${e.sent} nueva(s), ${e.suppressed} repetida(s), ${e.stale} caducada(s)/datos viejos, ${e.blocked.length} bloqueada(s) por controles, ${e.normal??0} sin relevancia suficiente, ${e.avoid??0} «conviene evitar», ${e.capped??0} por el límite`).join(' · ');
 el('al-eval').textContent=ev?('Última evaluación: '+ev):'Sin evaluación todavía (requiere observación MEXC y alertas activadas).';
 renderRelevance();renderRemote();
 const errs=[...(S.errors||[]),...(S.cycle_errors||[])];el('al-errors').textContent=errs.join(' · ');
 document.querySelectorAll('[data-revoke]').forEach(b=>b.onclick=()=>{if(confirm('¿Revocar este teléfono? Dejará de recibir alertas y tendrá que vincularse de nuevo.'))act({action:'revoke',device_id:b.dataset.revoke});});}
async function act(body,msg){if(busy){el('al-result').textContent='Hay otra acción en curso. Espera y vuelve a intentarlo.';return false;}busy=true;el('al-result').textContent='Procesando…';
 try{const r=await api('/api/alerts/control','POST',body);if(r.state)S=r.state;if(r.pairing){S.pairing=r.pairing;}
  el('al-result').textContent=msg||(r.usb?(r.usb.error?'Túnel USB no preparado: '+r.usb.error:r.usb.note):'Hecho.');render();return true;}
 catch(e){el('al-result').textContent='No se pudo: '+(e.message||e);return false;}finally{busy=false;}}
const CAT={destacada:['ok','Destacada'],normal:['warn','Normal'],evitar:['bad','Conviene evitar'],'sin datos':['warn','Sin datos']};
let relDirty=false;
function renderRelevance(){const R=S.relevance;if(!R)return;const c=S.counts||{};
 el('al-counts').textContent=`Última hora: ${c.notified_last_hour??0} notificación(es) de oportunidades/entradas (límite ${R.values.max_notifications_per_hour}) y ${c.risk_last_hour??0} de riesgo. Últimas 24 h: ${c.notified_24h??0} enviadas al teléfono, ${c.dashboard_only_24h??0} solo en el dashboard.`;
 el('al-rel-note').textContent=R.note+' '+R.score_note+' '+R.costs_note;
 if(!relDirty){el('al-rel').innerHTML=R.explained.map(r=>{const v=r.value;const input=typeof v==='boolean'?`<input type="checkbox" data-rel="${esc(r.key)}" ${v?'checked':''}>`:
  `<input type="number" data-rel="${esc(r.key)}" value="${esc(v)}" step="any" ${r.limits?`min="${r.limits[0]}" max="${r.limits[1]}"`:''}>`;
  return `<tr><td><code>${esc(r.key)}</code></td><td>${input}<br><small>propuesto: ${esc(r.default)}</small></td><td>${esc(r.text)}</td></tr>`;}).join('');
  document.querySelectorAll('[data-rel]').forEach(i=>i.oninput=i.onchange=()=>{relDirty=true;el('al-rel-result').textContent='Cambios sin guardar.';});}
 const ev=S.evaluations||[];el('al-evals').innerHTML=ev.length?ev.map(e=>{const k=CAT[e.category]||['warn',e.category||'—'];
  return `<tr><td>${when(e.at)}</td><td>${esc(e.symbol)} <small>${esc(e.market)} · ${esc(e.direction||'')}</small></td><td><span class="al-tag ${e.decision==='notificada'?'ok':e.decision==='conviene evitar'?'bad':'warn'}">${esc(e.decision)}</span>${e.category?' <span class="al-tag '+k[0]+'">'+esc(k[1])+'</span>':''}${e.score!=null?' <small>relevancia '+esc(e.score)+'</small>':''}</td>`+
  `<td><small>${esc([e.reason,...(e.reasons||[])].filter(Boolean).join(' · ')||(e.selected_because||[]).join(' · '))}</small></td></tr>`;}).join(''):'<tr><td colspan="4">Sin evaluaciones todavía (requiere observación MEXC y alertas activadas).</td></tr>';}
function relValues(){const out={};document.querySelectorAll('[data-rel]').forEach(i=>{out[i.dataset.rel]=i.type==='checkbox'?i.checked:Number(i.value);});return out;}
function renderRemote(){const R=S.remote;if(!R){el('al-remote-status').textContent='Dashboard remoto no disponible en este servidor.';return;}
 el('al-remote-enabled').checked=!!R.enabled;if(document.activeElement!==el('al-remote-interval'))el('al-remote-interval').value=R.interval_seconds;
 const L=R.last||{};el('al-remote-status').textContent=(R.enabled?'Publicación activada':'Publicación desactivada')+
  (L.at?` · último intento ${when(L.at)}: ${L.ok?'correcto':'con error'}${L.bytes?' · '+Math.round(L.bytes/1024)+' KB comprimidos':''}`:'')+(L.error?' · '+L.error:'')+' · '+R.note;
 el('al-remote-rules').textContent=R.rules;
 const active=S.devices.filter(d=>!d.revoked_at);el('al-remote-devices').innerHTML=active.length?active.map(d=>{const r=R.devices[d.id]||{};
  return `<tr><td>${esc(d.name)}<br><small>${esc(d.id)}</small></td><td>${r.enabled?'<span class="al-tag ok">activo</span> desde '+when(r.provisioned_at):r.revoked_at?'<span class="al-tag bad">revocado</span> '+when(r.revoked_at):'<span class="al-tag warn">no activado</span>'}${r.last_error?'<br><small class="fail">'+esc(r.last_error)+'</small>':''}</td>`+
  `<td>${when(r.last_published_at)}</td><td>${when(r.last_refresh_at||r.last_login_at)}<br><small>según Firebase Authentication</small></td>`+
  `<td><button data-remote-on="${esc(d.id)}">${r.enabled?'Reenviar acceso':'Activar en el teléfono'}</button>${r.enabled?` <button class="danger" data-remote-off="${esc(d.id)}">Revocar acceso remoto</button>`:''}</td></tr>`;}).join(''):'<tr><td colspan="5">Vincula primero un teléfono.</td></tr>';
 document.querySelectorAll('[data-remote-on]').forEach(b=>b.onclick=()=>act({action:'remote_provision',device_id:b.dataset.remoteOn},'Acceso enviado cifrado al teléfono por FCM. Abre la app para confirmar.'));
 document.querySelectorAll('[data-remote-off]').forEach(b=>b.onclick=()=>{if(confirm('¿Revocar el acceso remoto de este teléfono? Se borrará su copia en Firebase y se deshabilitará su usuario.'))act({action:'remote_revoke',device_id:b.dataset.remoteOff},'Acceso remoto revocado.');});}
function settings(){return {action:'settings',settings:{enabled:el('al-enabled').checked,opportunities:el('al-opps').checked,simulated:el('al-sim').checked,
 lockscreen_details:el('al-lock').checked,markets:{spot:el('al-spot').checked,futures:el('al-fut').checked}}};}
function fileNote(input,message){el(input.id+'-note').textContent=message;}
function selectedFile(input){const file=input.files&&input.files[0];fileNote(input,file?'Archivo seleccionado. Pulsa «Cargar» para guardarlo.':'Selecciona el archivo JSON de Firebase.');}
function readFile(input,action){const file=input.files&&input.files[0];
 if(!file){fileNote(input,'Primero pulsa «Elegir archivo» y selecciona el JSON.');return;}
 if(busy){fileNote(input,'Hay otra acción en curso. Espera y pulsa «Cargar» de nuevo.');return;}
 if(input.dataset.reading==='true')return;
 if(file.size>16000){fileNote(input,'Archivo demasiado grande: el máximo es 16 000 bytes. Selecciona el JSON de Firebase.');return;}
 if(!file.size){fileNote(input,'El archivo está vacío. Descárgalo de nuevo desde Firebase.');return;}
 input.dataset.reading='true';input.disabled=true;const button=el(input.id+'-upload');button.disabled=true;fileNote(input,'Leyendo el archivo…');
 const done=()=>{input.dataset.reading='false';input.disabled=false;button.disabled=false;};
 const r=new FileReader();r.onerror=r.onabort=()=>{fileNote(input,'No se pudo leer el archivo. Guárdalo en esta computadora y vuelve a seleccionarlo.');done();};
 r.onload=async()=>{
  try{const text=String(r.result).replace(/^\uFEFF/,'');
   try{JSON.parse(text);}catch{fileNote(input,'El archivo no es un JSON válido. Usa el archivo descargado de Firebase, sin modificarlo.');return;}
   fileNote(input,'Guardando en el servidor local…');
   const ok=await act({action,json:text},action==='server_credential'?'Credencial guardada cifrada.':'Configuración de la app cargada.');
   fileNote(input,el('al-result').textContent);if(ok)input.value='';
  }finally{done();}
 };
 try{r.readAsText(file);}catch{r.onerror();}}
function bind(){if(!el('al-card'))return;
 ['al-enabled','al-opps','al-sim','al-spot','al-fut','al-lock'].forEach(id=>el(id).addEventListener('change',()=>act(settings(),'Ajustes guardados.')));
 for(const[id,action]of [['al-gs','firebase_client'],['al-sa','server_credential']]){
  el(id).addEventListener('change',e=>selectedFile(e.target));
  el(id+'-upload').onclick=()=>readFile(el(id),action);
 }
 el('al-del-cred').onclick=()=>{if(confirm('¿Borrar la credencial del servidor FCM? Dejarán de enviarse alertas.'))act({action:'delete_server_credential'});};
 el('al-pair-open').onclick=()=>act({action:'pair_open'});el('al-usb').onclick=()=>act({action:'usb'});
 el('al-pair-cancel').onclick=()=>act({action:'pair_cancel'},'Vinculación cancelada.');
 el('al-test').onclick=()=>act({action:'test'},'Prueba en cola. Confírmala en el teléfono.');
 el('al-rel-save').onclick=async()=>{relDirty=false;const ok=await act({action:'settings',settings:{relevance:relValues()}},'Filtro guardado. Se aplica desde el próximo ciclo; no cambia las decisiones del bot.');
  el('al-rel-result').textContent=el('al-result').textContent;if(!ok)relDirty=true;};
 el('al-rel-reset').onclick=async()=>{if(!S||!S.relevance)return;const d={};S.relevance.explained.forEach(r=>d[r.key]=r.default);relDirty=false;
  await act({action:'settings',settings:{relevance:d}},'Valores propuestos restablecidos.');el('al-rel-result').textContent=el('al-result').textContent;};
 el('al-remote-enabled').onchange=()=>act({action:'remote_settings',settings:{enabled:el('al-remote-enabled').checked}},'Ajuste del dashboard remoto guardado.');
 el('al-remote-interval').onchange=()=>act({action:'remote_settings',settings:{interval_seconds:Number(el('al-remote-interval').value)}},'Intervalo guardado.');
 el('al-remote-check').onclick=()=>act({action:'remote_check'},'Comprobación hecha: mira el estado y los errores de esta sección.');
 el('al-remote-copy').onclick=()=>{try{navigator.clipboard.writeText(el('al-remote-rules').textContent);el('al-result').textContent='Reglas copiadas.';}catch{el('al-result').textContent='Selecciona el texto y cópialo manualmente.';}};
 load();}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',bind);else bind();
globalThis.PaperAlerts={reload:load};
})();
