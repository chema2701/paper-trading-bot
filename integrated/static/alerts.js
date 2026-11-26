'use strict';
// Phone alerts of the MEXC simulation (Estado → «Alertas al teléfono»). Every figure comes from /api/alerts/state.
// The only POSTs are the explicit buttons of this card. Secrets loaded here (service account) are sent once to the
// local server, which encrypts them with DPAPI and never returns them.
(()=>{
const el=id=>document.getElementById(id);
let S=null,timer=0,busy=false;
const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const when=v=>{if(!v)return '—';const d=new Date(v);return isNaN(d)?String(v):d.toLocaleString('es-MX',{timeZone:'America/Mexico_City',hour12:false});};
const KIND={opportunity:'Oportunidad',sim_entry:'Entrada simulada',sim_exit:'Salida simulada',test:'Prueba',pairing:'Vinculación',revoked:'Revocación'};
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
  `<td>${esc(a.instrument||a.title||'')}<br><small>${esc(a.action_text||'')}${a.policy?' · '+esc(a.policy):''}</small></td><td>${esc(a.status)}${a.deliveries.map(d=>`<br><small>${esc(d.device)}: ${esc(d.status)}${d.acked_at?' · recibida '+when(d.acked_at):''}${d.error?' · '+esc(d.error):''}</small>`).join('')}</td></tr>`).join(''):
  '<tr><td colspan="4">Sin alertas registradas.</td></tr>';
 const ev=Object.entries(S.evaluation||{}).map(([m,e])=>`${m}: ${e.signals} señal(es), ${e.sent} nueva(s), ${e.suppressed} repetida(s), ${e.stale} caducada(s)/datos viejos, ${e.blocked.length} bloqueada(s) por controles`).join(' · ');
 el('al-eval').textContent=ev?('Última evaluación: '+ev):'Sin evaluación todavía (requiere observación MEXC y alertas activadas).';
 const errs=[...(S.errors||[]),...(S.cycle_errors||[])];el('al-errors').textContent=errs.join(' · ');
 document.querySelectorAll('[data-revoke]').forEach(b=>b.onclick=()=>{if(confirm('¿Revocar este teléfono? Dejará de recibir alertas y tendrá que vincularse de nuevo.'))act({action:'revoke',device_id:b.dataset.revoke});});}
async function act(body,msg){if(busy)return;busy=true;el('al-result').textContent='Procesando…';
 try{const r=await api('/api/alerts/control','POST',body);if(r.state)S=r.state;if(r.pairing){S.pairing=r.pairing;}
  el('al-result').textContent=msg||(r.usb?(r.usb.error?'Túnel USB no preparado: '+r.usb.error:r.usb.note):'Hecho.');render();}
 catch(e){el('al-result').textContent='No se pudo: '+(e.message||e);}finally{busy=false;}}
function settings(){return {action:'settings',settings:{enabled:el('al-enabled').checked,opportunities:el('al-opps').checked,simulated:el('al-sim').checked,
 lockscreen_details:el('al-lock').checked,markets:{spot:el('al-spot').checked,futures:el('al-fut').checked}}};}
function readFile(input,action){const file=input.files&&input.files[0];if(!file)return;if(file.size>16000){el('al-result').textContent='Archivo demasiado grande';return;}
 const r=new FileReader();r.onload=()=>{input.value='';act({action,json:String(r.result)},action==='server_credential'?'Credencial guardada cifrada. Ya puedes borrar el archivo descargado.':'Configuración de la app cargada.');};r.readAsText(file);}
function bind(){if(!el('al-card'))return;
 ['al-enabled','al-opps','al-sim','al-spot','al-fut','al-lock'].forEach(id=>el(id).addEventListener('change',()=>act(settings(),'Ajustes guardados.')));
 el('al-gs').addEventListener('change',e=>readFile(e.target,'firebase_client'));
 el('al-sa').addEventListener('change',e=>readFile(e.target,'server_credential'));
 el('al-del-cred').onclick=()=>{if(confirm('¿Borrar la credencial del servidor FCM? Dejarán de enviarse alertas.'))act({action:'delete_server_credential'});};
 el('al-pair-open').onclick=()=>act({action:'pair_open'});el('al-usb').onclick=()=>act({action:'usb'});
 el('al-pair-cancel').onclick=()=>act({action:'pair_cancel'},'Vinculación cancelada.');
 el('al-test').onclick=()=>act({action:'test'},'Prueba en cola. Confírmala en el teléfono.');
 load();}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',bind);else bind();
globalThis.PaperAlerts={reload:load};
})();
