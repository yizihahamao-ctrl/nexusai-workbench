<script setup lang="ts">
import {computed,onMounted,ref} from 'vue'
import {ChartNoAxesCombined,Download,RefreshCw} from 'lucide-vue-next'
type Case={question:string,expected:string,results:string[],rank:number|null}
type Quality={strategy:string,top1:number,recall:number,mrr:number,rejected:string[],cases:Case[],p95?:number,false_hits?:{question:string,results:string[]}[]}
type Perf={concurrency:number,cache:boolean,requests:number,errors:number,hits:number,lookups?:number,rerank_hits?:number,rerank_calls?:number,first_p95?:number,repeat_p95?:number,p95:number,p50:number,qps:number}
type Sample={documents:number,quality:Quality[],negatives:string[]}
type Timing={p50:number,p95:number}
type Audit={name:string,verified:number,latency_ms:{full:Timing,cold:Timing,repeat:Timing},batches:{computed:number,hits:number,skipped:number}}
type Report=Sample & {transport?:string,optimization?:{timestamp:string,sets:Audit[]},timestamp:string,system:string,python:string,perf:Perf[],performance_strategy?:string,
 validation?:{timestamp:string,sets:(Sample & {name:string})[]}}
const props=defineProps<{api:(path:string)=>Promise<Report>}>()
const report=ref<Report>(),error=ref(''),selected=ref('advanced'),concurrency=ref(4),misses=ref(true)
const suite=ref('holdout')
const titles:Record<string,string>={hybrid:'原版混合',vector:'向量检索',bm25:'BM25',advanced:'新版混合',strict:'严格筛选'}
const sets=computed(()=>report.value?.validation?.sets||[])
const sample=computed(()=>sets.value.find(s=>s.name===suite.value)??report.value)
const date=computed(()=>suite.value==='perf'?report.value?.timestamp:report.value?.validation?.timestamp)
const quality=computed(()=>sample.value?.quality.find(q=>q.strategy===selected.value))
function choose(name:string){
 suite.value=name
 selected.value=name==='perf'?(report.value?.performance_strategy||'hybrid'):'advanced'
}
const cases=computed(()=>quality.value?.cases.filter(c=>!misses.value||c.rank!==1))
const perf=computed(()=>report.value?.perf.filter(p=>p.concurrency===concurrency.value)||[])
const cachedRun=computed(()=>perf.value.find(r=>r.cache))
const audit=computed(()=>report.value?.optimization?.sets.find(s=>s.name===suite.value))
const pct=(n:number)=>(n*100).toFixed(1)+'%'
async function load(){
 error.value=''
 try{report.value=await props.api('benchmark')
 const next=sets.value.some(s=>s.name===suite.value)?suite.value:'perf'
 if(!quality.value||suite.value!==next) choose(next)
}catch(e){error.value=e instanceof Error?e.message:'读取失败'}
}
onMounted(load)
function download(){
 const link=document.createElement('a')
 link.href=URL.createObjectURL(new Blob([JSON.stringify(report.value,null,2)],{type:'application/json'}))
 link.download='NexusAI-benchmark.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000)
}
</script>
<template>
<section class="bench">
<div class="heading"><h1><ChartNoAxesCombined/>评测中心</h1><div class="tools"><button title="刷新报告" @click="load"><RefreshCw/>刷新</button><button class="primary" :disabled="!report" @click="download"><Download/>导出 JSON</button></div></div>
<p role="alert" v-if="error">{{error}}</p>
<template v-if="report&&sample&&quality">
<div class="tabs datasets" v-if="sets.length">
<button v-for="s in sets" :key="s.name" :class="{on:suite===s.name}" @click="choose(s.name)">{{s.name==='holdout'?'独立测试集':'开发集'}} · {{(s.quality[0]?.cases.length||0)+s.negatives.length}} 题</button>
<button :class="{on:suite==='perf'}" @click="choose('perf')">接口压测</button>
</div>
<p>{{new Date(date||report.timestamp).toLocaleString()}} · 本机合成测试集 · {{sample.documents}} 篇文档 · {{quality.cases.length}} 道定位题 · {{sample.negatives.length}} 道无关题</p>
<div class="panel">
<div class="heading"><h2>检索质量</h2><div class="tabs"><button v-for="q in sample.quality" :key="q.strategy" :class="{on:selected===q.strategy}" @click="selected=q.strategy">{{titles[q.strategy]}}</button></div></div>
<div class="numbers">
<div><small>首位命中率</small>{{pct(quality.top1)}}</div>
<div><small>Recall@5</small>{{pct(quality.recall)}}</div>
<div><small>MRR@5</small>{{quality.mrr.toFixed(3)}}</div>
<div><small>无关题返回空结果</small>{{quality.rejected.length}} / {{sample.negatives.length}}</div>
</div>
<p class="timing" v-if="quality.p95!=null">离线检索 P95 为 <strong>{{quality.p95}} ms</strong> · 已预建索引，关闭查询缓存，不计 HTTP 和模型生成耗时。</p>
<div class="bars" v-for="q in sample.quality" :key="q.strategy"><span>{{titles[q.strategy]}}</span><div><div :style="{width:pct(q.recall)}" :class="{highlight:q.strategy===selected}"></div></div>{{pct(q.recall)}}</div>
<small>横条表示前五名命中目标文档的比例。每题只有一个目标，未命中时倒数排名计零。</small>
</div>
<div class="panel" v-if="audit">
<div class="heading"><h2>重排优化对照</h2><small>已逐题核对 {{audit.verified}} 道题 · 返回片段、顺序和得分全部一致</small></div>
<div class="audit">
<div><small>完整重排</small>{{audit.latency_ms.full.p50}} ms</div>
<div><small>首次检索</small>{{audit.latency_ms.cold.p50}} ms</div>
<div><small>立即重复</small>{{audit.latency_ms.repeat.p50}} ms</div>
</div>
<small>本组数据于 {{new Date(report.optimization!.timestamp).toLocaleString()}} 单独采集。以上为新版混合检索的离线中位耗时，每题前清空缓存。首次检索计算 {{audit.batches.computed}} 批，跳过 {{audit.batches.skipped}} 批。原样重复时复用 {{audit.batches.hits}} 批。耗时不含 HTTP、读库或生成。</small>
</div>
<div class="panel" v-if="suite==='perf'">
<div class="heading"><h2>{{titles[report.performance_strategy||'hybrid']}} · 接口压测</h2><div class="tabs"><button v-for="n in [1,4,8]" :key="n" @click="concurrency=n" :class="{on:n===concurrency}">{{n}} 并发</button></div></div>
<div class="tablewrap"><table><thead><tr><th>缓存</th><th>QPS</th><th>P50 (ms)</th><th>P95 (ms)</th><th>向量命中</th><th>失败 / 总数</th></tr></thead>
<tbody><tr v-for="p in perf" :key="String(p.cache)"><td>{{p.cache?'开启':'关闭'}}</td><td>{{p.qps}}</td><td>{{p.p50}}</td><td>{{p.p95}}</td><td>{{p.cache?pct(p.hits/(p.lookups||p.requests)):'—'}}</td><td>{{p.errors}} / {{p.requests}}</td></tr></tbody></table></div>
<p class="timing" v-if="cachedRun?.repeat_p95!=null">开启缓存时，首轮 P95 为 {{cachedRun.first_p95}} ms，重复请求为 {{cachedRun.repeat_p95}} ms。复用 {{cachedRun.rerank_hits}} 批，实际计算 {{cachedRun.rerank_calls}} 批。</p>
<small>{{report.transport==='asgi'?'进程内 ASGI，未经过网络':report.transport==='uvicorn'?'本机 HTTP':'优化前的本机 HTTP 快照'}} · {{report.system}} · Python {{report.python}} · /api/search · 已预建索引。每组 4 轮，每轮 16 条查询各重复 6 次，缓存逐轮清空。未计入生成耗时。</small>
</div>
<div class="panel">
<div class="heading"><h2>逐题复盘 · {{titles[selected]}}</h2><label><input type="checkbox" v-model="misses">只看首位未命中</label></div>
<div v-for="c in cases" :key="c.question" class="case"><div>{{c.question}}<small>目标为「{{c.expected}}」 · {{c.results.join(' › ')||'无结果'}}</small></div><span :class="{warn:c.rank!==1}">{{c.rank?'第 '+c.rank+' 位':'未命中'}}</span></div>
<p v-if="!cases?.length">所有目标均排在首位。</p>
<details><summary>无关问题明细</summary><div v-for="q in sample.negatives" :key="q" class="case"><div>{{q}}<small v-if="!quality.rejected.includes(q)">{{quality.false_hits?.find(h=>h.question===q)?.results.join(' › ')}}</small></div><span :class="{warn:!quality.rejected.includes(q)}">{{quality.rejected.includes(q)?'空结果':'误召回'}}</span></div></details>
</div>
<small>本页读取最近一次评测快照。运行 .venv/Scripts/python -m {{suite==='perf'?(report.transport==='asgi'?'backend.benchmark --in-process':'backend.benchmark'):'backend.validate_search'}} 后点击刷新。样本量有限，不能推断实际业务准确率或线上吞吐上限。</small>
</template>
</section>
</template>
<style scoped>
.audit{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:15px 0}
.audit>div{background:var(--panel);padding:12px;border-radius:10px;font-size:17px;font-weight:600}
@media(max-width:540px){.audit{grid-template-columns:1fr}.audit>div{display:flex;align-items:center;justify-content:space-between;font-size:15px}}
.bench{padding:34px 0;font-variant-numeric:tabular-nums}
h1,.heading,.tools,.tabs,.bars,.case{display:flex;align-items:center;gap:12px}
h1{font-size:26px;letter-spacing:0}
h1 svg{color:var(--brand)}
.heading,.case{justify-content:space-between}
.heading{flex-wrap:wrap;margin-bottom:12px}
.panel{margin:20px 0;padding:23px;border:1px solid var(--line);border-radius:16px}
.datasets{width:fit-content;margin-bottom:14px}
.bench .timing{display:block;font-size:13px;color:var(--sub);margin-bottom:18px}
.timing strong{display:inline;font-size:inherit;color:var(--brand);white-space:nowrap}
.tabs{flex-wrap:wrap;padding:4px;gap:2px;background:var(--panel);border-radius:10px}
.tabs button{font-size:13px;padding:5px 12px;color:var(--sub)}
.tabs .on{color:var(--brand);background:var(--bg);border-radius:7px;box-shadow:0 1px 4px #42398220}
.numbers{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:22px 0;font-size:25px;font-weight:600}
.numbers>div{background:var(--panel);border-radius:12px;padding:14px}
.bars{margin-bottom:12px;font-size:13px}
.bars span{width:68px}
.bars>div{flex:1;background:var(--panel);border-radius:10px;overflow:hidden}
.bars>div>div{height:10px;background:#bab0ff;border-radius:10px}
.bars .highlight{background:#694cf7}
.tablewrap{overflow:auto}
table{width:100%;text-align:right;white-space:nowrap;margin:6px 0 14px}
td,th{padding:10px 7px;border-bottom:1px solid var(--line)}
th{font-size:12px;color:var(--sub);font-weight:500}
td:first-child,th:first-child{text-align:left}
.case{padding:12px 0;border-bottom:1px solid var(--line)}
.case span{white-space:nowrap;color:#119675}
.case .warn{color:#c07a15}
label,summary{cursor:pointer}
details{margin-top:16px}
@media(max-width:760px){.numbers{grid-template-columns:1fr 1fr}.panel{padding:14px}.tools{font-size:13px}.tabs button{padding:5px 9px}.numbers>div{padding:10px}.numbers{font-size:21px}}
@media(max-width:600px){
.panel .heading .tabs{display:grid;grid-template-columns:repeat(3,1fr);flex:1 0 100%}
.panel .heading .tabs button{justify-content:center}
thead{display:none}
table,tbody{display:block}
tr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;padding:10px 0;border-bottom:1px solid var(--line)}
td{border:none;text-align:left;padding:0;font-size:13px}
td:before{display:block;color:var(--sub);font-size:11px}
td:nth-child(1):before{content:'缓存'}
td:nth-child(2):before{content:'QPS'}
td:nth-child(3):before{content:'P50 (ms)'}
td:nth-child(4):before{content:'P95 (ms)'}
td:nth-child(5):before{content:'向量命中'}
td:nth-child(6):before{content:'失败 / 总数'}
}
</style>
