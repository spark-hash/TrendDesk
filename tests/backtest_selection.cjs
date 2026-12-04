// Run with node tests/backtest_selection.cjs. Delay the first selection until after the second.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

async function run(){
  const nodes=new Map(),requests=new Map();
  function $(id){
    if(!nodes.has(id))nodes.set(id,{replaceChildren(){this.innerHTML=''}});
    return nodes.get(id);
  }
  const context=vm.createContext({$,window:{},setInterval(){},esc:String,number:String,
    request:url=>new Promise((resolve,reject)=>requests.set(url.split('/').at(-1),{resolve,reject}))});
  vm.runInContext(fs.readFileSync(require.resolve('../web/backtest.js'),'utf8'),context);
  function select(id){
    $('bt-history').value=id;
    return $('bt-history').onchange();
  }
  const complete=id=>({id,status:'complete',params:{symbols:['SPY'],settings:{}},message:id,errors:{},coverage:{},results:{}});
  const a=select('A'),b=select('B');
  requests.get('B').resolve(complete('B'));
  await b;
  requests.get('A').resolve(complete('A'));
  await a;
  assert.equal($('bt-status').textContent,'B');
  assert.match($('bt-results').innerHTML,/href="\/api\/backtests\/B\/export"/);
  const c=select('C');
  assert.equal($('bt-results').innerHTML,'');
  assert.equal($('bt-copy').disabled,true);
  requests.get('C').reject(Error('offline'));
  await c;
  assert.match($('bt-status').textContent,/offline/);
  assert.equal($('bt-results').innerHTML,'');
}
run().catch(error=>{console.error(error);process.exitCode=1});
