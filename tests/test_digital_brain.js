'use strict';
// Real archived vectors, current production controller, mocked DOM/canvas. Not visual approval.
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const file=process.argv[2];assert(file,'Pass the verified brain-fixture.json');
const fixture=JSON.parse(fs.readFileSync(file,'utf8')),script=fs.readFileSync('integrated/static/app.js','utf8');
const code=script.slice(script.indexOf('const BrainGeometry='),script.indexOf('// Unified read-only monitoring'));
const ids=new Map(),frames=new Map();let scheduled=0,draws=0,time=1000,viewportWidth=720;
const ctx=new Proxy({},{get:(_,name)=>name==='clearRect'?()=>{draws++;}:name==='arc'?(...args)=>{assert(args.every(Number.isFinite));assert(args[2]>0);}:()=>{},set:()=>true});
class Element{
 constructor(tag='div'){this.tag=tag;this.children=[];this.events={};this.value='';this.textContent='';this.checked=true;}
 replaceChildren(...items){this.children=items;}append(...items){this.children.push(...items);}
 addEventListener(name,handler){this.events[name]=handler;}setAttribute(name,value){this[name]=value;}
 getContext(){return ctx;}getBoundingClientRect(){return {width:viewportWidth,height:435,left:0,top:0};}
}
for(const match of fs.readFileSync('integrated/static/index.html','utf8').matchAll(/id="(brain-[^"]+)"/g))ids.set(match[1],new Element());
const document={hidden:false,documentElement:{},addEventListener(){}};
const get=id=>{assert(ids.has(id),id);return ids.get(id);};
const node=(tag,text)=>Object.assign(new Element(tag),{textContent:text});
const motion={matches:false,events:{},addEventListener(name,handler){this.events[name]=handler;}};
const context=vm.createContext({console,document,Date,Intl,Number,Math,Object,Set,Map,performance:{now:()=>time},
 $:get,node,date:v=>new Date(v).toISOString(),probability:v=>(100*v).toFixed(2)+'%',
 definition:(id,pairs)=>get(id).replaceChildren(...pairs.map(([a,b])=>node('pair',a+': '+(b??'—')))),
 table:(id,rows)=>get(id).replaceChildren(...rows.map(row=>node('row',row.join('|')))),
 Option:function(label,value){return Object.assign(new Element('option'),{textContent:label,value});},
 matchMedia:()=>motion,
 requestAnimationFrame:fn=>{frames.set(++scheduled,fn);return scheduled;},cancelAnimationFrame:id=>frames.delete(id)});
vm.runInContext(code,context);const run=s=>vm.runInContext(s,context),brain=context.PaperBrain;
const copy=v=>JSON.parse(JSON.stringify(v)),plain=id=>get(id).children.map(c=>c.textContent).join('\n');
let checks=0;function check(name,fn){fn();checks++;console.log('PASS '+name);}
function change(id,value){get(id).value=value;get(id).events.change();}
brain.update(fixture);const n=fixture.neural_explorer,real=n.samples.AAPL;
assert(real.trace,'Archive must contain an authentic AAPL vector');
const formatted=v=>new Intl.NumberFormat('es-MX',{maximumSignificantDigits:7}).format(v);
check('Historical provenance, exact calibrated probability and real input',()=>{
 assert(get('brain-source-state').textContent.includes('histórica'));
 assert(get('brain-source-state').textContent.includes('exploratoria'));
 assert.equal(get('brain-probability').textContent,(100*real.prediction.p_net).toFixed(2)+'%');
 assert(plain('brain-values').includes(formatted(real.trace.original[0])));
 assert(plain('brain-record-info').includes(n.model.model_sha256));
 assert(!get('brain-motion-note').textContent.includes('nuevos vectores guardados detectados'));
});
check('Both real independent heads and hidden neuron products',()=>{
 for(const target of ['up_5m','net_positive']){
  change('brain-target',target);change('brain-node','15');const t=real.trace.targets[target],network=n.model.networks[target];
  assert(plain('brain-values').includes(formatted(t.layers[0].a[0])));
  const weight=network.layers[0].weights[0][0];
  assert(get('brain-weights').children[0].textContent.includes(formatted(weight*real.trace.scaled[0])));
  change('brain-node','39');assert(plain('brain-values').includes((100*t.calibrated).toFixed(2)+'%'));
  assert(plain('brain-values').includes(formatted(t.raw)));
 }
});
check('SPY remains reference and invalid probabilities never displayed',()=>{
 change('brain-asset','SPY');assert.equal(get('brain-probability').textContent,'—');assert(get('brain-record-state').textContent.includes('referencia'));
 change('brain-asset','AAPL');const invalid=copy(fixture);invalid.neural_explorer.samples.AAPL.status='invalid';
 invalid.neural_explorer.alternatives.AAPL=[];brain.update(invalid);assert.equal(get('brain-probability').textContent,'—');
 const mismatch=copy(fixture);mismatch.neural_explorer.samples.AAPL.prediction.p_net=.99;brain.update(mismatch);assert.equal(get('brain-probability').textContent,'—');
 brain.update(fixture);
});
check('Record selection stays on saved evidence until following latest is enabled',()=>{
 const records=get('brain-record').children;assert(records.length>1,'Need real historical alternatives');
 change('brain-record',records[1].value);const prior=get('brain-probability').textContent;
 const next=copy(fixture);next.neural_explorer.alternatives.AAPL=[];brain.update(next);
 assert.equal(get('brain-probability').textContent,prior);assert.equal(get('brain-record').value,records[1].value);
 get('brain-follow').checked=true;get('brain-follow').events.change();assert.equal(get('brain-probability').textContent,(100*real.prediction.p_net).toFixed(2)+'%');
});
check('Cortex has hemispheres, folds, cerebellum, stem; projection remains finite',()=>{
 const mesh=run('BrainGeometry.cortex()'),graph=run('BrainGeometry.graph('+JSON.stringify(n.model.networks.net_positive)+')');
 assert.equal(graph.points.length,40);assert.equal(graph.edges.length,376);
 for(const kind of ['cortex','cerebellum','stem'])assert(mesh.points.some(p=>p.kind===kind));
 assert(mesh.points.filter(p=>p.kind==='cortex').every(p=>Math.abs(p.x)>=.044));
 for(const zoom of [.8,1,2.2])for(const yaw of [0,.6,1.57,3.14])for(const p of mesh.points){
  const projected=run('BrainGeometry.project('+JSON.stringify(p)+','+yaw+',.4,'+zoom+',720,435)');
  assert(Number.isFinite(projected.x)&&Number.isFinite(projected.y));
 }
 const views=[0,.65,1.57].map(yaw=>({yaw,points:mesh.points.map(p=>({...run('BrainGeometry.project('+JSON.stringify(p)+','+yaw+',.12,1,600,435)'),kind:p.kind})),edges:mesh.edges}));
 fs.writeFileSync(path.join(path.dirname(file),'brain-geometry.json'),JSON.stringify(views));
});
check('Canvas operates only while visible; zoom never changes stored evidence',()=>{
 const before=JSON.stringify(fixture);brain.setVisible(true);assert(draws>0);assert(frames.size>0);
 get('brain-zoom').value='2.2';get('brain-zoom').events.input();assert.equal(get('brain-zoom-value').textContent,'2.20×');
 viewportWidth=320;get('brain-zoom').events.input();assert.equal(JSON.stringify(fixture),before);brain.setVisible(false);assert.equal(frames.size,0);viewportWidth=720;
});
check('First live load is a baseline; only new saved head and record produces activity',()=>{
 const live=copy(fixture);live.neural_explorer.capture.no_live_updates=false;
 live.observation={model_observation:{enabled:true,summary:{registered:290,evaluated:202}}};
 brain.update(live);assert(!get('brain-motion-note').textContent.includes('esta actualización'));
 brain.update(live);assert(!get('brain-motion-note').textContent.includes('esta actualización'));
 const next=copy(live);next.neural_explorer.capture.journal_head='SOFTWARE_TEST_NEW_HEAD';
 next.neural_explorer.samples.AAPL.prediction.issued_at='2026-11-18T15:00:00Z';brain.update(next);
 assert(get('brain-motion-note').textContent.includes('1 nuevo vector'));brain.update(next);
 assert(!get('brain-motion-note').textContent.includes('esta actualización'));
 next.observation.model_observation.enabled=false;next.neural_explorer.capture.journal_head='SOFTWARE_TEST_PAUSED';
 next.neural_explorer.samples.AAPL.prediction.issued_at='2026-11-18T15:01:00Z';brain.update(next);
 assert(!get('brain-motion-note').textContent.includes('esta actualización'));assert(get('brain-source-state').textContent.includes('pausada'));
});
check('Reduced motion suppresses orbit and animated evidence pulse',()=>{
 motion.matches=true;motion.events.change({matches:true});brain.setVisible(true);
 const callback=frames.values().next().value;frames.clear();if(callback)callback(time+100);
 assert.equal(frames.size,0);assert.equal(get('brain-rotate').textContent,'Girar cerebro');brain.setVisible(false);
});
check('Readable coordinated dark palette',()=>{
 const css=fs.readFileSync('integrated/static/app.css','utf8').split('/* Midnight studio:')[1];
 const variables=Object.fromEntries([...css.slice(css.indexOf(':root{'),css.indexOf(':root[data-theme')).matchAll(/--([a-z-]+):(#\w{6})/g)].map(m=>[m[1],m[2]]));
 const luminance=hex=>hex.slice(1).match(/../g).map(s=>parseInt(s,16)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0);
 for(const token of ['text','muted','green','violet','danger'])assert((luminance(variables[token])+.05)/(luminance(variables.panel)+.05)>=4.5,token);
 assert(variables.bg==='#070b16');
});
check('Logout clears evidence, no network, training or storage operations in visual controller',()=>{
 brain.clear();for(const id of ['brain-feed','brain-weights','brain-record-info','brain-asset'])assert.equal(get(id).children.length,0);
 assert.equal(get('brain-probability').textContent,'—');assert.equal(frames.size,0);
 assert(!/fetch\(|localStorage|\/api\/control|setInterval\(/.test(code));
});
console.log(JSON.stringify({groups:checks,real_archive:true,visual_approval:false}));
