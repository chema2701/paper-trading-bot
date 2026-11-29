'use strict';
// Calculations of the «Análisis del bot» panel (integrated/static/terminal.js, PaperAnalysis._calc). No DOM, no network.
// usage: node tests/test_bot_analysis.js            -> runs the checks
//        node tests/test_bot_analysis.js --bot-ema  -> reads {closes,times} JSON on stdin, prints botEma 20/50 (used by test_bot_analysis.py)
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const sandbox={console};sandbox.globalThis=sandbox;vm.createContext(sandbox);
vm.runInContext(fs.readFileSync('integrated/static/terminal.js','utf8'),sandbox,{filename:'terminal.js'});
const A=sandbox.PaperAnalysis;assert(A&&A._calc,'PaperAnalysis no está definido en terminal.js');
const {ema,botEma,bollinger,rsi,compute}=A._calc;
if(process.argv.includes('--bot-ema')){const d=JSON.parse(fs.readFileSync(0,'utf8'));
 process.stdout.write(JSON.stringify({ema20:botEma(d.closes,d.times,20),ema50:botEma(d.closes,d.times,50)}));process.exit(0);}
const near=(a,b,eps,msg)=>assert(Math.abs(a-b)<=eps,`${msg}: ${a} vs ${b}`);

// parameters are the policy's (mexc/policy.py)
assert.strictEqual(A.RULES.fast,20);assert.strictEqual(A.RULES.slow,50);assert.strictEqual(A.RULES.warmup,60);assert.strictEqual(A.RULES.window,100);

// standard EMA: SMA seed, null before n values
{const v=[1,2,3,4,5,6];const e=ema(v,3);assert(e[0]===null&&e[1]===null);near(e[2],2,1e-12,'seed');near(e[3],3,1e-12,'ema3');near(e[5],5,1e-12,'ema5');
 assert(ema([1,2],3).every(x=>x===null),'pocos datos -> nulos');}

// RSI 14 (Wilder): classic reference series; exact unrounded values (the textbook 70.53… uses rounded averages)
{const c=[44.34,44.09,44.15,43.61,44.33,44.83,45.10,45.42,45.84,46.08,45.89,46.03,45.61,46.28,46.28,46.00,46.03,46.41,46.22];
 const r=rsi(c,14);assert(r.slice(0,14).every(x=>x===null),'RSI sin datos suficientes');
 [70.4641,66.2496,66.4809,69.3469,66.2947].forEach((v,k)=>near(r[14+k],v,0.0001,'RSI '+k));
 assert(rsi(c.slice(0,14),14).every(x=>x===null),'14 cierres no bastan para RSI 14');
 near(rsi(new Array(20).fill(5),14)[19],50,1e-12,'RSI plano');near(rsi(Array.from({length:20},(_,i)=>i),14)[19],100,1e-12,'RSI solo subidas');}

// Bollinger 20 / 2σ (population)
{const v=Array.from({length:20},(_,i)=>i+1),b=bollinger(v,20,2);assert(b.mid.slice(0,19).every(x=>x===null));
 near(b.mid[19],10.5,1e-12,'media');near(b.up[19]-b.mid[19],2*Math.sqrt(399/12),1e-9,'2 sigma');
 const f=bollinger(new Array(25).fill(3),20,2);near(f.up[24],3,1e-12,'banda plana');near(f.dn[24],3,1e-12,'banda plana');}

// bot EMA: window of the last 100 consecutive closes seeded with the first; WARMUP 60; never a value that cannot be reproduced
{const n=180,t=Array.from({length:n},(_,i)=>i*60000),c=t.map((_,i)=>100+Math.sin(i/7)*3+i*0.01);
 const e=botEma(c,t,20);
 assert(e.slice(0,99).every(x=>x===null),'antes de 100 velas la ventana del bot puede empezar fuera de los datos -> nulo');
 const ref=i=>{const k=2/21;let x=c[i-99];for(let j=i-98;j<=i;j++)x=c[j]*k+x*(1-k);return x;};
 for(const i of [99,120,179])near(e[i],ref(i),1e-9,'ventana 100 en '+i);
 // a gap inside the data starts a new run: values only after 60 consecutive bars of the new run
 const t2=t.slice(),gap=50;for(let i=gap;i<n;i++)t2[i]+=5*60000;const e2=botEma(c,t2,50);
 assert(e2.slice(0,gap+59).every(x=>x===null),'calentamiento de 60 velas tras un hueco');
 const ref2=i=>{const k=2/51,ws=Math.max(gap,i-99);let x=c[ws];for(let j=ws+1;j<=i;j++)x=c[j]*k+x*(1-k);return x;};
 for(const i of [gap+59,gap+80,179])near(e2[i],ref2(i),1e-9,'tras hueco en '+i);}

// compute(): a forming candle gets no indicator and does not change closed values; non-1-minute views use the standard EMA
{const cs=Array.from({length:70},(_,i)=>({t:i*300000,o:10,h:11,l:9,c:10+Math.cos(i/5),x:i}));
 const a=compute(cs,{oneMinute:false,forming:69}),b=compute(cs.slice(0,69),{oneMinute:false,forming:-1});
 for(const k of ['ema20','ema50','bbUp','bbDn','rsi'])assert.strictEqual(a[k][69],null,k+' en vela en formación');
 for(const k of ['ema20','ema50','bbMid','rsi'])near(a[k][68],b[k][68],1e-12,k+' igual sin la vela en formación');
 assert.strictEqual(a.exact,false);assert.strictEqual(a.closedN,69);
 assert.strictEqual(a.ema50[48],null);assert.notStrictEqual(a.ema50[49],null);
 const m=compute(cs.slice(0,30).map((k,i)=>Object.assign({},k,{t:i*60000})),{oneMinute:true,forming:-1});
 assert(m.ema20.every(x=>x===null)&&m.ema50.every(x=>x===null),'30 velas de 1 min -> datos insuficientes para las EMA del bot');
 assert.strictEqual(m.exact,true);}

// server series (mexc/chart.py bot_ema): used as is, one value per candle; the forming candle still gets none
{const cs=Array.from({length:5},(_,i)=>({t:i*900000,o:1,h:2,l:0.5,c:1+i/10,x:i})),bot=[null,[1,2],[1.1,2.1],[1.2,2.2],[1.3,2.3]];
 const r=compute(cs,{oneMinute:false,forming:4,bot});assert.strictEqual(r.server,true);assert.strictEqual(r.exact,true);
 assert.strictEqual(r.ema20[0],null);assert.strictEqual(r.ema20[3],1.2);assert.strictEqual(r.ema50[1],2);assert.strictEqual(r.ema20[4],null);assert.strictEqual(r.ema50[4],null);
 const f=compute(cs,{oneMinute:false,forming:-1,bot:bot.slice(1)});assert.strictEqual(f.server,false,'serie desalineada -> no se usa');}

// v2 panel: only the strategy's indicators start visible; candidates are labelled with the evaluation result
{const D=A.DEFAULTS;assert(D.ema20&&D.ema50&&!D.bb&&!D.rsi&&!D.adx&&!D.atr&&!D.rvol,'solo los usados por la estrategia visibles al inicio');
 assert(A.EVAL.ref.bps<0&&A.EVAL.adx.n>0,'resultado de evaluación presente');
 assert.strictEqual(A.POLICY_RULES.maxSpreadBps,5);assert.strictEqual(A.POLICY_RULES.retBars,15);assert.strictEqual(A.POLICY_RULES.rangeBars,30);
 // strategy rules on a known 1-minute uptrend: trend, 15-min return and 30-min range all "cumple"
 const cs=Array.from({length:40},(_,i)=>({t:i*60000,o:100+i*0.01,h:100+i*0.01+0.005,l:100+i*0.01-0.005,c:100+(i+1)*0.01,v:1,x:i}));
 const calc=compute(cs,{oneMinute:true,forming:-1,bot:cs.map(()=>[100.2,100.1]),stepMs:60000});
 const st={calc,opts:{candles:cs,oneMinute:true,fmt:v=>v.toFixed(3),market:'mx',strategy:{params:Object.assign({},A.POLICY_RULES,{stopPct:.02,takePct:.04,maxHold:15,allowShort:true}),spreadBps:3}}};
 const rows=A._calc.ruleRows(st),get=name=>rows.find(r=>r[0]===name);
 assert(get('Tendencia')[2].includes('alcista')&&get('Tendencia')[3]===true);
 assert.strictEqual(get('Impulso')[3],true);assert.strictEqual(get('Mercado errático')[3],true);assert.strictEqual(get('Spread')[3],true);
 st.opts.strategy.spreadBps=9;assert.strictEqual(A._calc.ruleRows(st).find(r=>r[0]==='Spread')[3],false);
 // spot (longs only) in a downtrend: a negative 15-min return must NOT count as «cumple»
 {const dn=cs.map((k,i)=>({t:k.t,o:101-i*0.01,h:101-i*0.01+0.005,l:101-i*0.01-0.005,c:101-(i+1)*0.01,v:1,x:i}));
  const sp={calc:compute(dn,{oneMinute:true,forming:-1,bot:dn.map(()=>[100.9,101]),stepMs:60000}),opts:{candles:dn,oneMinute:true,fmt:v=>v.toFixed(3),market:'mx',strategy:{params:Object.assign({},A.POLICY_RULES,{stopPct:.02,takePct:.04,maxHold:15,allowShort:false}),spreadBps:1}}};
  const r=A._calc.ruleRows(sp);assert.strictEqual(r.find(x=>x[0]==='Tendencia')[3],false);assert.strictEqual(r.find(x=>x[0]==='Impulso')[3],false,'spot: retorno negativo no cumple');
  sp.opts.strategy.params.allowShort=true;assert.strictEqual(A._calc.ruleRows(sp).find(x=>x[0]==='Impulso')[3],true,'futuros: corto con retorno negativo cumple');}
 st.opts.oneMinute=false;st.opts.candleMinutes=5;assert(A._calc.ruleRows(st).find(r=>r[0]==='Impulso')[2].includes('velas de 1 min'),'agregadas: no se inventa el retorno');}

// stale data warning: an old last closed candle is flagged, a fresh one is not
{const mk=(t)=>({calc:{closedN:1},opts:{candles:[{t}],candleMinutes:1,timeLabel:x=>String(x)}});
 assert(A.staleText(mk(Date.now()-3*86400000)).startsWith('Datos antiguos'),'velas de hace días -> aviso');
 assert.strictEqual(A.staleText(mk(Date.now()-120000)),'','vela reciente -> sin aviso');
 const agg=mk(Date.now()-50*60000);agg.opts.candleMinutes=60;assert.strictEqual(A.staleText(agg),'','vela horaria cerrada hace poco -> sin aviso');}

console.log('test_bot_analysis: OK (EMA, EMA del bot, Bollinger, RSI, vela en formación, datos insuficientes)');
