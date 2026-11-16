'use strict';
// All interaction uses this authenticated startup cache. No fetch, timer or random values.
let nnData=null,nnCacheKey=null,nnAsset='AAPL',nnTarget='up_5m',nnStage='input',nnForecast=0;
let nnChoice={kind:'input',index:0};
const nnStatuses={pending:'PENDIENTE',evaluated:'EVALUADO',missing:'AUSENTE',absent:'AUSENTE',invalid:'INVÁLIDO'};
function nnNumber(v){return typeof v==='number'&&Number.isFinite(v)?new Intl.NumberFormat('es-MX',{maximumSignificantDigits:7}).format(v):'Desconocido';}
function nnProbability(v){return typeof v==='number'&&Number.isFinite(v)?(v*100).toFixed(2)+'%':'—';}
function nnSamples(){return nnData?[nnData.samples[nnAsset],...(nnData.alternatives?.[nnAsset]||[])]:[];}
function nnSample(){return nnSamples()[nnForecast];}
function nnTrace(){const s=nnSample();return s&&s.status!=='invalid'&&s.status!=='absent'?s.trace?.targets[nnTarget]||null:null;}
function nnNetwork(){return nnData.model.networks[nnTarget];}
function nnParagraph(parent,text,className=''){parent.append(element('p',className,text));}
function nnMetadata(label,value){const d=element('div');d.append(element('dt','',label),element('dd','',value));return d;}
function clearNeural(){
  nnData=null;nnCacheKey=null;
  for(const id of ['nn-network','nn-inspect','nn-features','nn-metadata','nn-asset','nn-stage','nn-forecast'])$(id).replaceChildren();
  for(const id of ['nn-capture','nn-probability','nn-reason','nn-expiry','nn-outcome','nn-result-title','nn-rule-score','nn-rule-note','nn-input-date'])$(id).textContent='';
}
function renderNeural(data){
  const key=data.model.model_sha256+'|'+data.capture.journal_head+'|'+data.capture.available+'|'+Object.values(data.samples).map(s=>s.stale).join(',');
  if(key===nnCacheKey)return;
  nnData=data;nnCacheKey=key;nnForecast=0;
  if(activeView==='neural'){
    $('page-title').textContent='Red neuronal';
    $('page-description').textContent='Entiende el MLP real. Explora una predicción registrada.';
  }
  const symbols=Object.keys(data.samples);
  if(!symbols.includes(nnAsset))nnAsset=symbols[0];
  $('nn-asset').replaceChildren(...symbols.map(symbol=>{const o=element('option','',symbol+(symbol==='SPY'?' · referencia':''));o.value=symbol;return o;}));
  $('nn-asset').value=nnAsset;$('nn-target').value=nnTarget;
  const c=data.capture;
  $('nn-capture').textContent=c.available?`Captura verificada · corte ${date(c.cut)} (Ciudad de México). `+(c.exploratory?'Antecedente exploratorio anterior al 10 de noviembre; no pertenece a las diez sesiones. ':'Solo evidencia de esta captura. ')+ 'Sin actualización en vivo.':'Sin captura. La arquitectura y sus parámetros son reales; entradas, activaciones, probabilidades y resultados permanecen desconocidos.';
  if(c.available&&c.no_live_updates===false)$('nn-capture').textContent=`Caché de observación independiente · recepción ${date(c.cut)} (Ciudad de México). Vectores registrados; actualización por minuto, sin consultas de mercado por interacción. No pertenece al protocolo original.`;
  $('nn-version').textContent=`${data.model.version} · MLP · 2 clasificadores independientes. SHA256 del modelo: ${data.model.model_sha256}. Contrato: ${data.model.contract_sha256}. El recorrido numérico se contrasta con predict_proba, la calibración existente y las probabilidades registradas (tolerancia absoluta 10⁻¹²), antes de servir la captura.`;
  const costs=data.model.costs;
  $('nn-costs').textContent=`Costos congelados: spread completo ${costs.spread_bps} pb; deslizamiento ${costs.slippage_bps_per_side} pb por lado; comisión ${costs.fee_bps_per_side} pb por lado. Son supuestos del experimento, no spread observado ni comisiones comprobadas de una operación.`;
  nnRenderSelection();
}
function nnRenderSelection(){
  if(!nnData)return;
  const s=nnSample(),p=s.prediction,t=nnTrace(),network=nnNetwork();
  $('nn-forecast').replaceChildren(...nnSamples().map((sample,i)=>{const o=element('option','',(i===0?'Último · ':'')+(nnStatuses[sample.status]||'INVÁLIDO')+' · '+date(sample.prediction?.signal_time));o.value=String(i);return o;}));
  $('nn-forecast').value=String(nnForecast);$('nn-forecast').disabled=nnSamples().length<2;
  $('nn-target-description').textContent=network.label+'. '+(nnTarget==='up_5m'?'Compara cierres separados por cinco minutos.':'Usa aperturas proxy y costos congelados; no mide una ganancia realizada.');
  $('nn-probability').textContent=nnProbability(t?.calibrated);
  $('nn-state').textContent=nnStatuses[s.status]||'INVÁLIDO';
  $('nn-reason').textContent=s.reason;
  $('nn-expiry').textContent=p?'Datos de una captura; caducados para nuevas decisiones. Plazo original: '+date(p.valid_until)+'.':'Datos desconocidos; no se sustituyen por cero.';
  if(p&&nnData.capture.no_live_updates===false)$('nn-expiry').textContent=(s.stale?'Pronóstico caducado. ':'Pronóstico reciente según su disponibilidad registrada. ')+'Vence: '+date(p.valid_until)+'. Política congelada NO OPERAR.';
  $('nn-metadata').replaceChildren(
    nnMetadata('Activo / horizonte',nnAsset+' · 5 minutos'),
    nnMetadata('Versión',nnData.model.version),
    nnMetadata('Emisión original',date(p?.issued_at)),
    nnMetadata('Señal / cierre de barra',date(p?.signal_time)),
    nnMetadata('Disponibilidad registrada',date(p?.input_available_at)),
    nnMetadata('Final del horizonte',date(p?.forecast_end)));
  const o=s.outcome;
  $('nn-result-title').textContent=s.status==='evaluated'&&o?'Resultado registrado':s.status==='pending'?'Resultado pendiente':s.status==='invalid'?'Registro inválido':'Sin resultado observado';
  if(s.status==='evaluated'&&o){
    const value=o[nnTarget],ret=nnTarget==='up_5m'?o.future_return_5m:o.net_return;
    $('nn-outcome').textContent=(value===1?'El evento ocurrió.':'El evento no ocurrió (incluye retorno cero).')+' Retorno '+(nnTarget==='up_5m'?'entre cierres: ':'neto proxy con costos: ')+nnNumber(ret*100)+'%. Evaluado: '+date(o.observed_at)+(o.late?' · Resolución tardía registrada.':'.')+' Evidencia auténtica verificada; no es beneficio de trading.';
  }else $('nn-outcome').textContent=s.status==='pending'?'La captura no registra todavía una evaluación. El paso del tiempo no inventa una etiqueta.':s.status==='missing'?'Falta evidencia posterior en el registro. No se infiere acierto, fallo ni retorno.':'No existe un resultado válido verificable para mostrar.';
  const rules=nnData.samples[nnAsset];
  $('nn-rule-score').textContent=typeof rules.rule_score==='number'?nnNumber(rules.rule_score)+' / 100':'No disponible';
  $('nn-rule-note').textContent='Reglas diarias archivadas · '+(rules.rule_date?'hasta '+rules.rule_date+' · ':'')+'Otra medida; no es una probabilidad ni forma parte del MLP.';
  $('nn-shape').textContent=network.sizes.join(' → ')+' → calibración';
  $('nn-input-date').textContent=p?`Valores registrados para la barra ${date(p.timestamp)}; disponibles ${date(p.input_available_at)} (Ciudad de México). Datos caducados; no se usan para operar.`:'Sin vector registrado ni fecha disponible. Se conservan las quince variables con valores desconocidos.';
  nnRenderStages();nnRenderFeatures();nnRenderInspection();
}
function nnStages(){
  const network=nnNetwork();
  const stages=[{id:'input',title:'Entradas · '+network.sizes[0],note:'Variables del contrato, antes del escalador.'},
    {id:'scale',title:'Escalador',note:'StandardScaler compartido; parámetros de entrenamiento fijos.'}];
  network.layers.forEach((layer,i)=>stages.push({id:'layer'+i,title:i===network.layers.length-1?'Salida · 1':'Oculta '+(i+1)+' · '+network.sizes[i+1],note:i===network.layers.length-1?'Sigmoide: probabilidad sin calibrar.':'ReLU: conserva valores positivos y lleva negativos a cero.'}));
  stages.push({id:'calibration',title:'Calibración',note:'Platt propio de este objetivo, posterior al clasificador.'});
  return stages;
}
function nnChoose(choice,stage,focusId){
  nnChoice=choice;nnStage=stage;nnRenderStages();nnRenderFeatures();nnRenderInspection();
  if(focusId)$(focusId)?.focus({preventScroll:true});
}
function nnButton(label,description,choice,stage,id,wide=false){
  const b=element('button','nn-node'+(wide?' nn-node-wide':''),label);b.type='button';b.id=id;
  b.setAttribute('aria-label',description);b.setAttribute('aria-pressed',String(JSON.stringify(choice)===JSON.stringify(nnChoice)));
  b.addEventListener('click',()=>nnChoose(choice,stage,id));return b;
}
function nnRenderStages(){
  const stages=nnStages(),net=nnNetwork();
  $('nn-stage').replaceChildren(...stages.map(s=>{const o=element('option','',s.title);o.value=s.id;return o;}));
  $('nn-stage').value=nnStage;
  const cards=stages.map((stage,i)=>{
    const card=element('section','nn-stage'+(stage.id===nnStage?' stage-current':''));
    const heading=element('div','nn-stage-heading');heading.append(element('span','nn-step',String(i+1)),element('span','',stage.title));
    const nodes=element('div','nn-nodes');
    if(stage.id==='input')nnData.model.features.forEach((f,j)=>nodes.append(nnButton(String(j+1),f.label,{kind:'input',index:j},stage.id,'nn-node-input-'+j)));
    else if(stage.id==='scale')nodes.append(nnButton('z = (x − μ) / σ','Explorar el escalador',{kind:'scale'},stage.id,'nn-node-scale',true));
    else if(stage.id==='calibration')nodes.append(nnButton(nnProbability(nnTrace()?.calibrated),'Explorar la calibración posterior',{kind:'calibration'},stage.id,'nn-node-calibration',true));
    else {
      const l=Number(stage.id.slice(5)),last=l===net.layers.length-1;
      for(let j=0;j<net.sizes[l+1];j++)nodes.append(nnButton(last?nnProbability(nnTrace()?.raw):String(j+1),last?'Salida sin calibrar':'Capa oculta '+(l+1)+', neurona '+(j+1),{kind:'layer',layer:l,index:j},stage.id,`nn-node-layer-${l}-${j}`,last));
    }
    card.append(heading,nodes,element('p','',stage.note));return card;
  });
  $('nn-network').replaceChildren(...cards);
}
function nnRenderFeatures(){
  const sample=nnSample(),features=nnData.model.features;
  $('nn-features').replaceChildren(...features.map((f,i)=>{
    const b=element('button','nn-feature');b.type='button';
    b.setAttribute('aria-pressed',String(nnChoice.kind==='input'&&nnChoice.index===i));
    const label=element('span');label.append(element('strong','',String(i+1)+'. '+f.label),element('small','',f.name+' · '+f.unit));
    const original=element('span'),scaled=element('span');
    original.append(element('span','nn-mobile-label','Original'),element('code','',nnNumber(sample.trace?.original[i]??sample.original?.[i])));
    scaled.append(element('span','nn-mobile-label','Escalado z'),element('code','',nnNumber(sample.trace?.scaled[i])));
    b.append(label,original,scaled);b.addEventListener('click',()=>{nnChoose({kind:'input',index:i},'input');$('nn-inspect').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'nearest'});});return b;
  }));
}
function nnRenderInspection(){
  const box=$('nn-inspect'),sample=nnSample(),trace=nnTrace(),network=nnNetwork();box.replaceChildren();
  if(nnChoice.kind==='input'){
    const i=nnChoice.index,f=nnData.model.features[i];
    box.append(element('h3','',f.label));nnParagraph(box,f.explanation);
    nnParagraph(box,'Contrato: '+f.name+' = '+f.formula,'nn-numeric');
    nnParagraph(box,'Original: '+nnNumber(sample.trace?.original[i]??sample.original?.[i])+' '+f.unit+'. Escalado z: '+nnNumber(sample.trace?.scaled[i])+'.');
    nnParagraph(box,'Media de entrenamiento μ = '+nnNumber(f.mean)+'; escala σ = '+nnNumber(f.scale)+'.','nn-numeric');
    nnParagraph(box,f.reference?'SPY es referencia. Esta variable no autoriza una compra de SPY.':'El valor describe el pasado disponible al emitir la predicción; no es una causa demostrada del resultado.');
  }else if(nnChoice.kind==='scale'){
    box.append(element('h3','','Escalado antes de ambos clasificadores'));
    nnParagraph(box,'El mismo StandardScaler transforma las quince variables. Resta la media y divide por la escala guardadas en entrenamiento. No se ajusta con esta captura.');
    nnParagraph(box,'zᵢ = (xᵢ − μᵢ) / σᵢ','nn-numeric');
    nnParagraph(box,'Consulta μ, σ y ambos valores seleccionando una entrada. Un valor desconocido no se reemplaza por cero.');
  }else if(nnChoice.kind==='calibration'){
    const c=network.calibration;
    box.append(element('h3','','Calibración posterior · '+(nnTarget==='up_5m'?'subida 5m':'neto positivo')));
    nnParagraph(box,'Este calibrador logístico independiente transforma el logit de la salida sin calibrar. Fue ajustado en el experimento congelado y aquí solo se aplica.');
    nnParagraph(box,`q = recortar(p, 0.000001, 0.999999); L = log(q / (1 − q)); P = sigmoide(${nnNumber(c.coefficient)} × L + ${nnNumber(c.intercept)})`,'nn-numeric');
    nnParagraph(box,'Salida sin calibrar: '+nnProbability(trace?.raw)+' · logit: '+nnNumber(trace?.logit)+' · probabilidad calibrada: '+nnProbability(trace?.calibrated)+'.');
    nnParagraph(box,trace?'Recorrido verificado contra la inferencia existente y la probabilidad registrada.':'Sin vector válido: la fórmula es real, pero no hay cálculo de una predicción disponible.');
  }else {
    const l=nnChoice.layer,j=nnChoice.index,layer=network.layers[l],last=l===network.layers.length-1;
    box.append(element('h3','',last?'Salida del clasificador · antes de calibrar':`Capa oculta ${l+1} · neurona ${j+1}`));
    nnParagraph(box,last?'Combina las ocho activaciones anteriores y aplica una sigmoide. Su salida todavía no es la probabilidad calibrada.':'Una neurona combina las entradas de la etapa anterior con pesos y un sesgo. ReLU conserva el resultado positivo y convierte el negativo en cero. Su número es un índice, no un concepto aprendido con nombre.');
    nnParagraph(box,'s = Σ (entradaᵢ × pesoᵢ) + sesgo; activación = '+(last?'1 / (1 + exp(−s))':'máximo(0, s)'),'nn-numeric');
    nnParagraph(box,'Sesgo: '+nnNumber(layer.biases[j])+' · s: '+nnNumber(trace?.layers[l].z[j])+' · activación: '+nnNumber(trace?.layers[l].a[j]),'nn-numeric');
    const details=element('details'),summary=element('summary','',`Ver las ${layer.weights.length} conexiones de entrada y sus valores`);
    const wrap=element('div','nn-weight-wrap'),table=element('table'),head=element('thead'),hr=element('tr');
    ['Entrada','Peso','Valor de entrada','Producto'].forEach(v=>hr.append(element('th','',v)));head.append(hr);
    const body=element('tbody');
    layer.weights.forEach((weights,k)=>{
      const value=l===0?sample.trace?.scaled[k]:trace?.layers[l-1].a[k],row=element('tr');
      [l===0?nnData.model.features[k].name:'Neurona '+(k+1),nnNumber(weights[j]),nnNumber(value),nnNumber(typeof value==='number'?value*weights[j]:null)].forEach(v=>row.append(element('td','',v)));body.append(row);
    });table.append(head,body);wrap.append(table);details.append(summary,wrap);box.append(details);
    nnParagraph(box,trace?'Activación reproducida desde los pesos congelados. Los productos muestran una suma matemática, no una atribución causal.':'Sin vector registrado válido: pesos y sesgo reales, activación desconocida.');
  }
}
$('nn-asset').addEventListener('change',()=>{nnAsset=$('nn-asset').value;nnForecast=0;nnRenderSelection();});
$('nn-forecast').addEventListener('change',()=>{nnForecast=Number($('nn-forecast').value);nnRenderSelection();});
$('nn-target').addEventListener('change',()=>{nnTarget=$('nn-target').value;nnRenderSelection();});
$('nn-stage').addEventListener('change',()=>{
  const stage=$('nn-stage').value;
  const choice=stage==='input'?{kind:'input',index:0}:stage==='scale'?{kind:'scale'}:stage==='calibration'?{kind:'calibration'}:{kind:'layer',layer:Number(stage.slice(5)),index:0};
  nnChoose(choice,stage);
});
if(state?.neural_explorer)renderNeural(state.neural_explorer);
