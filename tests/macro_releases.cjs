const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
async function run(){
  const nodes=new Map();
  const $=id=>{if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',hidden:false});return nodes.get(id)};
  const report={group:'employment',title:'非农就业报告',published:'2026-12-04T08:30:00-05:00',
    agency:'BLS',status:'ready',period:'2026-11-01',frequency:'month',source:'https://www.bls.gov/',
    calendar_source:'https://fred.stlouisfed.org/',before_vintage:'2026-12-03',after_vintage:'2026-12-04',
    rows:[{title:'新增非农就业',actual:-.6,previous:16.5,revised_previous:14.4,previous_period:'2026-10-01',
      digits:1,unit:'万人',revision_status:'revised',source:'https://fred.stlouisfed.org/series/PAYEMS',
      revisions:[{period:'2026-09-01',before:6,after:.3}]}]};
  const data={items:[report],busy:false,checked:'2026-12-04T15:00:00Z',coverage:['就业'],errors:[]};
  let fail=false;
  const context=vm.createContext({$,window:{},document:{hidden:false},setInterval(){},setTimeout(){},clearTimeout(){},
    number:(v,d)=>Number(v).toFixed(d),esc:v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
    request:async()=>{if(fail)throw Error('offline');return data}});
  vm.runInContext(fs.readFileSync(require.resolve('../web/macro-releases.js'),'utf8'),context);
  await context.window.loadMacroReleases(true);
  let html=$('macro-releases').innerHTML;
  for(const text of ['-0.6 万人','16.5 万人','14.4 万人','前期原值','前期修订值','更早期修订','2026 年 9 月'])assert.ok(html.includes(text),text);
  report.rows[0].actual=null;report.rows[0].actual_note='缺少基期';report.rows[0].title='<img src=x onerror=alert(1)>';
  report.status='partial';await context.window.loadMacroReleases(true);
  html=$('macro-releases').innerHTML;assert.ok(html.includes('部分读数缺失')&&html.includes('缺少基期'));assert.ok(!html.includes('<img'));
  report.status='pending';report.rows=[];report.note='等待来源同步';await context.window.loadMacroReleases(true);
  html=$('macro-releases').innerHTML;assert.ok(html.includes('等待数据同步')&&!html.includes('<table>'));
  fail=true;await context.window.loadMacroReleases(true);assert.equal($('macro-releases').innerHTML,html);assert.match($('macro-releases-errors').textContent,/offline/);
  console.log('PASS release values, revisions, missing base, pending state, escaping and offline retention');
}
run().catch(e=>{console.error(e);process.exitCode=1});
