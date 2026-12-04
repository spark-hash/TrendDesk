"""Render the local acceptance report from review_workbench.py's aggregate results."""
from html import escape
from pathlib import Path
from statistics import median
import json

root=Path(__file__).resolve().parents[1]
data=root/'data'
def read(name):
    return json.loads((data/f'review-{name}.json').read_text(encoding='utf8'))

def table(headers,rows):
    def cells(values,tag):
        return '<tr>'+''.join(f'<{tag}>{escape(str(v))}</{tag}>' for v in values)+'</tr>'
    return '<div class="scroll"><table><thead>'+cells(headers,'th')+'</thead><tbody>'+''.join(cells(row,'td') for row in rows)+'</tbody></table></div>'

def pct(n):
    return f'{n:+.2f}%'

scores=read('audit-scores')
stocks=read('audit-stocks')
market=read('audit-market')
bubble=read('audit-bubble')
liquidity=read('audit-liquidity')

page=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>功能验收与回测 · TrendDesk 1.14.2</title>
<style>:root{color-scheme:dark}body{margin:auto;max-width:72rem;background:#101614;color:#e4ece7;font:16px/1.65 system-ui,sans-serif;padding:2rem clamp(1rem,4vw,4rem)}h1,h2{line-height:1.25}h2{margin-top:2em}a,th{color:#b7e7a7}.scroll{overflow:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.55rem .7rem;border-bottom:1px solid #3b4841}th{white-space:nowrap}details{margin:1rem 0}summary{cursor:pointer}nav a{margin-right:1.2rem}</style><script src="theme.js"></script><link rel="stylesheet" href="theme.css">
<body class="research-report"><main><a href="/">返回工作台</a><h1>功能验收与回测</h1><p>TrendDesk 1.14.2 · 2026 年 11 月 27 日 · 行情截至 11 月 25 日美股收盘</p>
<p>8 只股票的高开仓分没有稳定跑赢同股同期对照。持仓越价提醒、分钟线缺口、宏观事件修订以及 AI 历史统计都发现了可复现的问题，本版已经修复。策略的触发参数沿用上一版。</p>
<nav><a href="#scores">开仓评分</a><a href="#stocks">个股与长线</a><a href="#market">大盘与泡沫</a><a href="#operations">功能验收</a><a href="review-1.14.1.html">上次复盘</a></nav>
<h2 id="scores">高开仓分之后发生了什么</h2>
<p>NVDA、AAPL、MSFT、TSLA、AMD、AMZN、META、GOOGL，2025-05-29 至 2026-11-25，分三个半年窗口。每天固定美东 13:00，以当时已收盘的日线、小时线和 15 分钟线计算两类分数。次根开盘入场，第 26 根 15 分钟线收盘退出。单边手续费 2.5、滑点 5 个基点。同股同月全部有效观察构成对照，按各组的股票和月份构成加权。</p>
<p>共 2,992 个有效股票日，每个股票日各评估两种形态。每个半年末尾有 8 个股票日未满持有期，合计剔除 24 个。最差不利波动按持有期最低价相对含成本入场价计算。</p>''']
rows=[]
for name,bands in scores['bands'].items():
    for band in ('<60','60–79','80–99','100'):
        r=bands.get(band)
        rows.append([name,band,r['n'],f"{r['win']:.1f}%",pct(r['net']),pct(r['control']),pct(r['worst_mae'])] if r else [name,band,0,'—','—','—','—'])
page.append(table(('形态','分数','股票日','净胜率','平均净收益','对照净收益','最差不利波动'),rows))
page.append('<h3>时间分块复核</h3><p>单列最后一段中 2026 年 6 月至 11 月 25 日。把至少 80 分与同股同月低于 60 分的观察比较。从这六个整组月份有放回地抽取 4,000 轮，同月不同股票一起抽取。区间为月度分块自助法的 95% 百分位范围；有信号的月份少于三个时不报区间。该区间已被历史研究使用过，还需新行情前瞻验证。</p>')
page.append(table(('形态','有效高分数','有信号月 / 总月','高分平均超额','95% 范围','没有高分的月份'),
    [(k,v['n'],f"{v['active_months']} / {v['months']}",pct(v['excess']), '至'.join(pct(x) for x in v['interval']) if v['interval'] else '月份不足',
      '、'.join(m[5:] for m in v['empty_months'])) for k,v in scores['held'].items()]))
page.append('<p>回调组区间跨零。突破组只有 4 次，集中在 2 个月，4,000 轮里有 318 轮抽不到信号。两类结果都不足以支持调整门槛。</p><h2 id="stocks">个股顶底、财报与长线</h2><p>8 只股票在 2014 年起的日线档案中预热，只在收盘后计算。长线每五个交易日取样，次日开盘至第 60 日收盘，费用同上。多条观察共享持有期，大型科技股和仍上市股票占比高。</p>')
page.append(table(('长线条件','样本','净胜率','平均净收益','同股同月对照','最差不利波动'),
    [(k,v['n'],f"{v['win']:.1f}%",pct(v['net']),pct(v['control']),pct(v['worst_mae'])) for k,v in stocks['timing'].items()]))
page.append('<p>下表看底部预警后 20 个交易日的标的涨跌，未计交易成本。公司组用当日之前已公开、距今不超过 150 天的季度财报分类。公司恶化组还要求近期跌幅超过 SPY；系统性抛售组要求 SPY 同期回落且公司财务仍增长。两组样本的行业和日期组成有差异。牛市回调幅度是事后分组，不能用于当时选股。</p>')
page.append(table(('底部预警场景','有效样本','平均涨跌'),[(k.split(' / ')[0],v[0],pct(v[1])) for k,v in stocks['bottom'].items() if k.endswith(' / 全部')]))
page.append('<details><summary>查看按行业代理和股价波动率划分的个股顶底</summary><p>波动率为事前 20 个交易日日收益标准差，以 2% 分档。表中顶部为原五项见顶确认的等级变化，底部为早期预警，二者各自统计。顶部方向收益取股价涨跌幅的相反数。行业代理沿用工作台映射。</p>')
page.append(table(('行业代理 / 波动率','底部次数','底部方向收益','顶部次数','顶部方向收益'),[(k,stocks['bottom'][k][0],pct(stocks['bottom'][k][1]),v[0],pct(v[1])) for k,v in sorted(stocks['top'].items())]))
page.append('</details><h2 id="market">大盘模型和相似行情</h2><p>以每段危机内首次底部预警取样。若未报警，单列首次收盘回撤至少 10% 当天作为相似行情工具的测试点。匹配样本及其后续 60 日、距离标准化均限于危机开始前。另选回撤相差不超过 2 个百分点、匹配期与后续 60 日均避开既定危机的 5 个普通日期。两组样本内部至少相距 60 个交易日。</p>')
page.append(table(('留出时期','观察日','底部预警','SPY 后 20 日实际','相似日中位数','同回撤普通日中位数'),[(r['name'],r['day'],'触发' if r['alarm'] else '全段未触发',pct(r['actual']),pct(median(x[1] for x in r['similar'])),pct(median(x[1] for x in r['control']))) for r in market['crises']]))
page.append('<p>三个观察点都比相似日中位数弱。2020 年 2 月 20 日至 3 月 23 日没有底部预警。固定门槛全历史顶部仍为 0 次预警、47 个标注顶部。底部基线有 46 轮预警、30 轮配对，其中仅 4 轮提前。去掉广度改善后剩 4 轮预警、2 轮配对；去掉波动修复剩 4 轮、3 轮配对；去掉信用稳定剩 43 轮、28 轮配对。去掉分项同时降低可得分，这个实验不能独立估计该指标的预测贡献。</p>')
page.append('<p>四项技术分均有完整资料的 154 天里，上涨确认与下跌确认的 Spearman 秩相关为 −0.900，顶部与底部预警为 −0.400。前者多在描述同一趋势的两个方向，不能当作两份独立证据。该完整样本只占历史的一小部分。</p>')
page.append('<details><summary>逐年宏观评分资料覆盖</summary><p>每个交易日可计算的宏观分项权重之和，再求该年平均；满覆盖为 100%。沿用历史冻结版本，缺项保留缺失。</p>')
page.append(table(('年份','平均覆盖'),[(k,f'{v}%') for k,v in market['coverage'].items()]))
page.append('</details><h3 id="bubble">泡沫指数的历史证据</h3><p>核查 AI Bubble Monitor 的 31 个季末截面和 30 条近期订阅记录。61 条均读到当日详情，44 条由发布方标为历史重构。31 个季末全部属于重构。下表使用季末后次日开盘起、随后 20 个交易日收盘权益的最大回撤，保留负号。</p>')
page.append(table(('发布方季末等级','次数','QQQ 回撤中位数','最差一次'),[(k,v[0],pct(v[1]),pct(v[2])) for k,v in bubble['drawdowns'].items()]))
page.append('<p>原始订阅有发布时间、且每日详情明确标为非重构的只有 17 条。其中 12 条走满 5 日，全部为正常等级，QQQ 的 5 日回撤中位数为 −6.40%。20 日及 60 日成熟样本均为零。高等级的实时预测效果仍无可比样本。<a href="https://aibubblemonitor.com/api/v2/feed">发布方订阅源</a></p><h2>低流动性标的的成本压力</h2><p>DGRS，2026-05-29 至 11-25，共评估 3,273 根 15 分钟线，期间单根成交中位数约 349 股。每种策略独立以 10 万美元起始，延用工作台风险、目标和持有规则，真实跳空按开盘处理。成交量限制使用下单时已知的上一根成交量的 1%，只约束入场。缺少逐笔盘口和退出容量，仍可能高估可成交性。</p>')
rows=[]
for kind,label in [('breakout','突破'),('pullback','回调')]:
    for slip in (5,25,50):
        for cap in (None,.01):
            n,r,dd,hits,gaps=liquidity['stress'][str((kind,slip,cap))]
            rows.append([label,slip,'1%' if cap else '不限',n,hits,gaps,pct(r),f'{dd:.2f}%'])
page.append(table(('形态','单边滑点 bp','数量上限','成交笔数','触及上限','跳空止损','账户净收益','最大回撤'),rows))
page.append('<p>限制成交量后投入资金大幅降低，账户回撤也随之缩小。该组仅检验一只低成交量 ETF。</p><h2 id="operations">逐项功能验收</h2>')
page.append(table(('工作台入口','本轮证据与改动','仍需取得的证据'),[
('行情与自选','用独立 OpenD 连接在休市时实际断开再连，两次均报告收盘。修复乱序、非有限数值和超前报价覆盖新价。加入连接、断开、首条盘中新价的本地时间记录。自选排序有重启回归。','真实开市时段的断线恢复延迟。'),
('多周期图形','8 股、3 个窗口、日线/小时/15 分钟共 2,880 次截断比对，命中 3,703 个活动指标，差异为零。AAPL、MSFT 逐根写入与分批重放的 111 条新确认，时间、价格、证据完全一致。','其余周期和数据商事后改价需另验。'),
('开仓评分','分开展示突破和回调的样本数、同股同月收益、胜率和最差不利波动。评分明细可打开本报告。','高分稀少，固定时刻的观察不能代表全交易时段。'),
('日内图与背离','SPY 2025-11-28 半日场共 210 根；移除 10:35 这根后，MACD / RSI 首次确认从 10:36 / 10:39 推迟至 11:18。缺口后重新预热并禁止跨缺口配对。DGRS 十一月 18 个交易日共收到 7,019 根，11-16 缺开盘分钟，单日重取仍仅 389 根，全天 VWAP 暂停。','自然缺失那一分钟没有原始成交记录，无法验证补回后的读数。'),
('个股顶底与行业','按行业、两档事前波动、财务恶化与系统性抛售分组，见上表。','大盘股占比高，组内事件可能重叠。'),
('基本面与长线','用修订前后两个截止日期验证历史年报，在 10-K/A 可见后才更新，缺可比财年时不报同比。页面标注实际申报表型。分别验证长线两类时机。','历史 8 股的结果不能代表所有行业或小盘股。'),
('大盘顶底与宏观评分','按冻结规则复查删项结果及逐年数据覆盖。顶部固定门槛没有一次报警。','预警权重的独立增量价值仍不确定。'),
('历史相似与失效','完成三次整段危机留出和同回撤深度比较。无预警的危机单独计数。','三段危机不足以估算稳定的预测误差。'),
('宏观发布日历','修正同一发布事件改期后重复、取消后仍显示以及非纽约时区误读。乱序修订、取消、夏令时、断网回退均有测试。实读 BEA 得到 115 项；BLS 本轮返回 HTTP 403。','BLS 当前实时日程仍依赖官方恢复访问或本地缓存。'),
('AI 泡沫指数','分别核对有发布时间的记录和重构历史，并与 QQQ 比较，见上表。','尚无非重构高风险读数的成熟对照。'),
('新闻、翻译和 FinancialJuice','8 条真实标题及 4 条对照句按美股方向标注。旧规则分歧 3/12，修后 0/12。核对 12 条经济数据译文、两条央行否定句和三条公告/市场标题，17 条中 1 条把预测语气译得过强，已修改新翻译提示。','标签由本轮评审者给出；没有独立人工双标。旧缓存译文不会由此自动重译。'),
('持仓提醒与日志','模拟掉线、恢复后首价跳空越线、同批下一价回升、旧包晚到和重启。第一条越价报价记入数据库，只调用一次桌面通知。','未在真实 Windows 休眠唤醒中测量桌面弹窗。'),
('策略回测','DGRS 成交量、跳空及三个滑点档的净收益和最差回撤见上表。','需要更多低成交量股票和逐笔盘口。'),
('AI 接入与用量','真实调用发现并修复大盘解读 HTTP 500。盲核同一 SPY 快照时，深入模式正确区分两种分母但过长；快速模式将 75 个极值误写为 75% 覆盖率，还虚构了 27 分门槛。改为程序直接显示日期、规则分和配对统计，AI 写短评，数字或长度越界则回退至快照。','两个模型各抽一个市场时点；替换版本或输入后仍需复核定性叙述。'),
('托盘升级与保存','在临时目录中断下载、重新校验并暂存。以隔离端口、配置目录和互斥量编译同一 Windows 启动器，注入新版 SQLite 事务失败，启动器成功回退旧测试服务。重开后 1/1 条信号相同，完整性检查通过。','故障演练使用测试服务和数据库，实际安装另经健康检查。')]))
page.append('<h3>真实 AI 核验</h3><p>同一份 2026-11-25 SPY 快照，最后一次调用的回执如下。两种模式均成功交付定性分析和程序计算的配对率 30/46（65.2%）、极值覆盖率 30/75（40.0%）。这两次之外，修复前两个 HTTP 500 请求也已送达上游计量，修复接口后两次盲核合计使用 34,841 token。</p>')
rows=[]
for k,label in [('routine','快速'),('deep','深入')]:
    r=read('verified-'+k)
    rows.append([label,r['model'],r['effort'] or '默认，未回传',r['tokens']['input_tokens'],r['tokens']['output_tokens'],r['tokens']['total_tokens']])
page.append(table(('模式','实际模型','回传推理强度','输入','输出','合计'),rows))
page.append('<p>第四轮 ChatGPT 复核提出按时间分块复验，已加入上方最后六个月对照。此次未依据结果重新优化交易参数。数据来自本机 moomoo 复权行情、SEC 公司申报、冻结的大盘模型与发布方历史快照。<a href="bottom-scenario-validation.html">六类底部场景原始研究</a> · <a href="review-1.14.1.html">前一版功能复盘</a></p></main></html>')
(root/'web/review-1.14.2.html').write_text('\n'.join(page),encoding='utf8')
