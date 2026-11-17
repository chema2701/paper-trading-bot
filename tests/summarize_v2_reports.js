'use strict';
const fs=require('fs'),path=require('path'),assert=require('assert');
const directory=path.resolve(__dirname,'../docs/integrated/reports');
function read(file){const b=fs.readFileSync(file);return (b[0]===255&&b[1]===254?b.toString('utf16le'):b.toString('utf8')).replace(/^\uFEFF/,'');}
for(const name of fs.readdirSync(directory).filter(n=>n.startsWith('v2-')&&n.endsWith('.txt'))){const file=path.join(directory,name);fs.writeFileSync(file,read(file),'utf8');}
const names=['v2-final-all-01.txt','v2-final-corrections-01.txt','v2-path-final-02.txt','v2-gate-final-01.txt','v2-trace-final-01.txt'];
const latest=new Map();
for(const name of names){let pending=null;for(const line of read(path.join(directory,name)).split(/\r?\n/)){
 const test=line.match(/^test_\S+ \(([^)]+)\) \.\.\. /);if(test)pending=test[1];
 const outcome=line.match(/(?:\.\.\. |^)(ok|FAIL|ERROR)$/);if(pending&&outcome){latest.set(pending,{outcome:outcome[1],report:name});pending=null;}
}}
const unresolved=[...latest].filter(([,value])=>value.outcome!=='ok');
assert.strictEqual(unresolved.length,0,JSON.stringify(unresolved));
const result={distinct_python_cases:latest.size,unresolved_cases:unresolved,retries_counted_once:true,
 first_combined_invocation_all_passed:false,reports:names,cases:Object.fromEntries(latest)};
fs.writeFileSync(path.join(directory,'v2-test-summary.json'),JSON.stringify(result,null,2)+'\n','utf8');
console.log(JSON.stringify({distinct_python_cases:latest.size,unresolved_cases:unresolved.length,retries_counted_once:true}));
