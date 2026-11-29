'use strict';
// Modelo → «Viabilidad económica»: evidence of viabilidad-v1 and the prospective PAPER tracking of the frozen strategies.
// Read-only: the only request is GET /api/viability. No orders, no buttons that change anything.
(()=>{
const el=id=>document.getElementById(id);
let timer=0;
const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const pct=(v,d=2)=>v==null||isNaN(v)?'—':(v>0?'+':'')+Number(v).toFixed(d)+' %';
const cls=v=>v==null?'neutral':v>0?'pos':v<0?'neg':'neutral';
const CRIT={'1_expectancy':'expectativa no demostrada (IC 95 % incluye 0)','2_sample':'muestra insuficiente','3_risk':'drawdown sobre el límite','3b_vs_reference':'no mejora a la referencia','4_cost_stress':'no resiste costos peores'};
const verdict=v=>String(v??'—').replace(/\b(1_expectancy|2_sample|3_risk|3b_vs_reference|4_cost_stress)\b/g,k=>CRIT[k]);
function visible(){const v=el('view-model');return v&&!v.hidden&&typeof csrf!=='undefined'&&csrf;}
async function load(){clearTimeout(timer);
 if(!visible()){timer=setTimeout(load,1000);return;}
 try{render(await api('/api/viability'));}
 catch(e){el('vb-status').textContent='Seguimiento no disponible: '+(e.message||e);el('vb-status').className='badge';}
 finally{timer=setTimeout(load,60000);}}
function curve(points){
 if(!points||points.length<2)return '<p class="fine">La curva aparece tras dos aperturas diarias marcadas.</p>';
 const W=520,H=120,P=6,vals=points.flatMap(p=>[p[1],p[2]]),lo=Math.min(...vals),hi=Math.max(...vals),span=hi-lo||1;
 const xy=(i,v)=>[(P+i*(W-2*P)/(points.length-1)).toFixed(1),(H-P-(v-lo)/span*(H-2*P)).toFixed(1)];
 const line=k=>points.map((p,i)=>xy(i,p[k]).join(',')).join(' ');
 return `<svg class="vb-curve" viewBox="0 0 ${W} ${H}" role="img" aria-label="Patrimonio paper frente a la referencia"><polyline class="vb-ref" points="${line(2)}"/><polyline class="vb-eq" points="${line(1)}"/></svg>
  <p class="fine vb-legend"><span class="vb-key vb-key-eq"></span>Estrategia (paper) <span class="vb-key vb-key-ref"></span>Comprar y mantener 1/N (referencia)</p>`;}
function strategy(s){
 const p=s.progress||{},d=s.decisions_by_origin||s.decisions_days||{},rep=s.replay||{},w=Object.entries(s.current_weights||{});
 const ok=(rep.mismatches||[]).length===0;
 return `<article class="vb-strategy"><div class="card-heading"><div><span class="section-kicker">${esc(s.market)} · ${esc(s.role||'')}</span><h3>${esc(s.label||s.id)}</h3></div>
  <span class="badge ${p.complete?'on':''}">${p.complete?'Duración mínima cumplida: evaluar':'En curso · '+esc(p.days)+'/'+esc(p.days_required)+' días · '+esc(p.trades)+'/'+esc(p.trades_required)+' operaciones'}</span></div>
  <div class="mx-tiles vb-tiles">
   <div class="mx-tile"><span>Rendimiento paper</span><strong class="${cls(s.return_pct)}">${pct(s.return_pct)}</strong><small>Referencia: ${pct((s.reference_buy_and_hold-1)*100)}</small></div>
   <div class="mx-tile"><span>Drawdown máximo</span><strong>${pct(-s.max_drawdown_pct)}</strong><small>Desde la congelación</small></div>
   <div class="mx-tile"><span>Costos pagados</span><strong>${pct(-s.costs_paid_pct,3)}</strong><small>Financiación: ${pct(-s.funding_paid_pct,3)}</small></div>
   <div class="mx-tile"><span>Días prospectivos</span><strong>${esc(s.prospective_days??0)}</strong><small>${esc(d.en_vivo||0)} en vivo · ${esc(d.reconstruido||0)} reconstruidos tras un corte${d.previa_congelacion?' · '+esc(d.previa_congelacion)+' previo a la congelación (no cuenta)':''}</small></div></div>
  ${curve(s.curve)}
  <dl class="mx-status"><dt>Parámetros congelados</dt><dd>${esc(s.family)} ${esc(JSON.stringify(s.params))} · sha256 ${esc(String(s.spec_sha256).slice(0,12))}… · ${esc(s.frozen_at)}</dd>
   <dt>Última decisión</dt><dd>${esc(s.last_decision_day)} (cierre UTC; se ejecuta en la apertura siguiente)</dd>
   <dt>Posición objetivo</dt><dd>${w.length?w.map(([a,v])=>esc(a)+' '+(v*100).toFixed(1)+' %').join(' · '):'Efectivo (sin exposición)'}</dd>
   <dt>Repetición determinista</dt><dd class="${ok?'pass':'fail'}">${ok?'OK · '+esc(rep.rebalance_days)+' decisiones recalculadas iguales':'DIFERENCIAS: '+esc(JSON.stringify(rep.mismatches).slice(0,200))}</dd>
   <dt>Criterio de aceptación</dt><dd>${esc(s.acceptance&&s.acceptance.rule)}</dd>
   ${s.last_error?`<dt>Último aviso</dt><dd class="warn">${esc(s.last_error)}</dd>`:''}</dl></article>`;}
function render(S){
 el('vb-status').textContent='Solo paper · sin dinero real';el('vb-status').className='badge on';
 el('vb-summary').innerHTML=(S.summary||[]).map(r=>`<tr><td>${esc(r.market)}</td><td>${esc(r.best)}</td><td class="${cls(r.test_ann)}">${r.test_ann==null?'—':pct(r.test_ann*100,1)}</td><td>${esc(r.ci95)}</td><td>${r.test_dd==null?'—':pct(-r.test_dd*100,1)}</td><td>${esc(verdict(r.verdict))}</td></tr>`).join('');
 el('vb-recommendation').textContent=S.recommendation||'';
 el('vb-strategies').innerHTML=(S.strategies||[]).map(strategy).join('')||'<p class="fine">Sin estrategias congeladas.</p>';}
document.addEventListener('DOMContentLoaded',()=>{if(el('vb-card'))load();});
globalThis.PaperViability=Object.freeze({reload:load});
})();
