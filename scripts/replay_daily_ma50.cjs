// Reproduce the eight-stock holdout with the same classifier used by the chart.
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..');
const {prepare,replay}=vm.runInNewContext(fs.readFileSync(path.join(root,'web/daily-averages.js'),'utf8')+';dailyAverages');
const totals={};
const symbols=['AAPL','AMD','AMZN','GOOGL','META','MSFT','NVDA','TSLA'];
for(const symbol of symbols){
  const bars=JSON.parse(fs.readFileSync(path.join(root,'data/turning-replay-20261125',symbol+'.json'),'utf8'));
  const rows=bars.map(({time,open,high,low,close})=>{
    assert.ok(low>0&&low<=open&&open<=high&&low<=close&&close<=high);
    return [time.slice(0,10),high,low,close,open];
  });
  const result=replay(prepare(rows),50,'阻力','下行');
  assert.equal(result.start,'2022-08-05');
  assert.equal(result.end,'2026-11-25');
  for(const [group,rounds] of Object.entries(result.rounds)){
    const total=totals[group]??={rounds:0};
    total.rounds+=rounds;
    for(const {h,groups} of result.horizons){
      const stats=total[h]??={down:0,count:0};
      stats.down+=groups[group].wins;
      stats.count+=groups[group].count;
    }
  }
}
console.log(JSON.stringify({symbols,start:'2022-08-05',end:'2026-11-25',totals},null,2));
