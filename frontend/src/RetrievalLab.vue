<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowRight, ChevronDown, FlaskConical, LoaderCircle, RotateCcw, Search, SlidersHorizontal } from 'lucide-vue-next'

type Hit = {
  doc:number; part:number; page:number|null; body:string; name:string
  cosine:number; bm25:number; score:number; fusion_score?:number; matched:string[]
  reason:string; cross?:number|null; fusion_rank?:number; vector_rank?:number; lexical_rank?:number
}
type Trace = {
  query:string; rewritten:string; terms:string[]; removed:string[]
  count:number; elapsed_ms:number; reranker:string; warning:string
  rerank_stats?:{computed:number; hits:number; skipped:number}
  baseline:Hit[]; results:Hit[]; candidates:Hit[]
  shortlisted:number|null; before_strict:number; control_warning?:string
}
const props = defineProps<{
  api:(path:string, init?:RequestInit)=>Promise<any>
  docs:{id:number,name:string}[]
}>()
const examples = ['太阳能板除尘需要留什么证明','足球比赛几个人','机器过热时留下什么信息']
const cases = [
  ['计划作业重新启用后会自动补上昨天漏掉的那次吗？','定时任务暂停'],
  ['试用期间反响很差，谁能把软件退回原版？','版本灰度发布'],
  ['灾备测试怎样判断找回来的业务信息对不对？','数据库恢复演练']
]
const defaults = () => ({
  fusion:'rrf', weight:0.7, threshold:0.5, limit:3, chunk_size:320, overlap:40,
  rewrite:true, rerank:true, strict:false, candidate_limit:8, relative_floor:.8, controlled:false
})
const config = ref(defaults())
const corpus = ref<'demo'|'mine'|'replay'>('demo')
const doc = ref<number>()
const text = ref(examples[0])
const trace = ref<Trace>()
const error = ref('')
const busy = ref(false)
const expanded = ref(false)
const snapshot = ref('')
const ranWith = ref(defaults())
const mine = computed(()=>corpus.value==='mine')
const empty = computed(()=>mine.value && !props.docs.length)
const body = computed(()=>JSON.stringify({
  ...config.value, text:text.value.trim(), corpus:corpus.value, doc:mine.value?doc.value:undefined
}))
const dirty = computed(()=>trace.value && snapshot.value!==body.value)
const groups = computed(()=>[
  {title:ranWith.value.controlled?'同条件对照':'原版检索', note:ranWith.value.controlled?'候选 '+Math.max(8,ranWith.value.limit)+' · 首位比例 80%':'固定分块 320 / 40', list:trace.value?.baseline??[]},
  {title:'实验方案', note:ranWith.value.fusion==='rrf'?'RRF 融合':'加权融合', list:trace.value?.results??[]}
])
const target = computed(()=>corpus.value==='replay' && cases.find(c=>c[0]===trace.value?.query)?.[1])
function rank(list:Hit[]){
  const i=list.findIndex(h=>h.name===target.value)
  return i<0?'未命中':'第 '+(i+1)+' 位'
}
function replay(){
  corpus.value='replay'
  config.value={...defaults(),controlled:true,limit:5,candidate_limit:12,relative_floor:.65}
  expanded.value=true
  example(cases[0][0])
}
function position(hit:Hit){
  return (hit.page?'第 '+hit.page+' 页 · ':'')+'片段 '+hit.part
}
function width(score:number){
  return Math.max(0,Math.min(score,1))*100+'%'
}
let request:AbortController|undefined
onUnmounted(()=>request?.abort())
function clear(){
  request?.abort()
  request=undefined
  trace.value=undefined
  busy.value=false
  error.value=''
}
watch([corpus,doc],clear,{flush:'sync'})
watch(()=>props.docs,docs=>{
  if(mine.value && doc.value!=null && !docs.some(d=>d.id===doc.value)) doc.value=undefined
})
async function run(){
  if(!text.value.trim()||empty.value)return
  clear()
  const controller=new AbortController()
  request=controller
  busy.value=true
  const payload=body.value
  const parameters={...config.value}
  try{
    const result:Trace=await props.api('lab/search',{
      method:'POST', headers:{'Content-Type':'application/json'},body:payload,signal:controller.signal
    })
    if(controller.signal.aborted)return
    snapshot.value=payload
    ranWith.value=parameters
    trace.value=result
  }catch(e){
    if(!controller.signal.aborted)error.value=e instanceof Error?e.message:'检索失败，请稍后重试'
  }finally{
    if(request===controller){busy.value=false;request=undefined}
  }
}
function example(q:string){
  text.value=q
  run()
}
onMounted(run)
</script>

<template>
  <section class="lab">
    <div class="line heading">
      <h1><FlaskConical/>检索实验室</h1>
      <small>仅在本机检索，不调用云端模型</small>
    </div>
    <form class="panel" @submit.prevent="run">
      <div class="line">
        <div class="tabs" role="group" aria-label="选择检索范围">
          <button type="button" :aria-pressed="corpus==='demo'" @click="corpus='demo'">示例库</button>
          <button type="button" :aria-pressed="corpus==='replay'" @click="replay">漏答复盘</button>
          <button type="button" :aria-pressed="mine" @click="corpus='mine'">我的知识库</button>
        </div>
        <select v-if="mine" v-model="doc" aria-label="选择文档范围" :disabled="empty">
          <option :value="undefined">全部文档</option>
          <option v-for="d in docs" :key="d.id" :value="d.id">{{d.name}}</option>
        </select>
        <small v-else>{{corpus==='replay'?42:16}} 篇合成文档，仅供检索测试</small>
      </div>
      <div class="search">
        <input id="lab-query" type="search" aria-label="检索问题" v-model="text" placeholder="输入问题，比较两种检索方案" required maxlength="300">
        <button class="primary" :disabled="busy||empty||!text.trim()">
          <LoaderCircle v-if="busy" class="animate-spin"/><Search v-else/>{{busy?'检索中':'运行对比'}}
        </button>
      </div>
      <div v-if="!mine" class="examples">
        <button type="button" v-for="q in corpus==='replay'?cases.map(c=>c[0]):examples" :key="q" @click="example(q)">{{q}}</button>
      </div>
      <div class="line tuning">
        <button type="button" :aria-expanded="expanded" aria-controls="lab-params" @click="expanded=!expanded">
          <SlidersHorizontal :size="16"/>检索参数<ChevronDown :size="16" :class="{flip:expanded}"/>
        </button>
        <small>{{config.fusion==='rrf'?'RRF':'加权融合'}} · Top {{config.limit}} · 阈值 {{config.threshold.toFixed(2)}}</small>
        <button v-if="expanded" type="button" class="reset" @click="config=defaults()"><RotateCcw :size="15"/>重置参数</button>
      </div>
      <div v-show="expanded" id="lab-params">
        <div class="settings">
          <label>重排候选数 <output>{{config.rerank?Math.max(config.limit,config.candidate_limit):'关闭'}}</output>
            <input aria-label="重排候选数" type="range" min="1" max="20" v-model.number="config.candidate_limit" :disabled="!config.rerank">
          </label>
          <label>首位分数比例 <output>{{Math.round(config.relative_floor*100)}}%</output>
            <input aria-label="首位分数比例" type="range" min="0" max="1" step=".05" v-model.number="config.relative_floor">
          </label>
          <label>融合方式
            <select v-model="config.fusion">
              <option value="rrf">RRF 倒数排名融合</option>
              <option value="weighted">加权融合</option>
            </select>
          </label>
          <label>返回数量 <output>{{config.limit}}</output>
            <input type="range" min="1" max="10" step="1" v-model.number="config.limit">
          </label>
          <label>相关性阈值 <output>{{config.threshold.toFixed(2)}}</output>
            <input type="range" min="0" max="1" step="0.01" v-model.number="config.threshold">
          </label>
          <label>语义 / 关键词权重 <output>{{Math.round(config.weight*100)}} / {{100-Math.round(config.weight*100)}}</output>
            <input type="range" min="0" max="1" step="0.05" v-model.number="config.weight">
          </label>
          <label>分块长度 <output>{{config.chunk_size}} 字符</output>
            <input type="range" min="120" max="480" step="10" v-model.number="config.chunk_size">
          </label>
          <label>相邻重叠 <output>{{config.overlap}} 字符</output>
            <input type="range" min="0" max="100" step="5" v-model.number="config.overlap">
          </label>
        </div>
        <div class="line">
          <label><input type="checkbox" v-model="config.controlled">同条件对照</label>
          <label><input type="checkbox" v-model="config.rewrite">查询改写</label>
          <label><input type="checkbox" v-model="config.rerank">候选重排</label>
          <label><input type="checkbox" v-model="config.strict">严格筛选（知识问答）</label>
          <small>参数只用于本次对比，调整后请重新运行。</small>
        </div>
        <small class="method">同条件对照只还原候选数与首位分数比例（8、80%），其余参数一致。候选数至少等于返回数量，比例为 0 时关闭相对过滤。</small>
        <small v-if="mine" class="method">实验最多处理 25,000 字和 250 个片段。超出范围时请选择较短的文档。</small>
      </div>
    </form>
    <p v-if="empty" class="panel" role="status">知识库还没有文档。请先上传文档，或切换到示例库。</p>
    <div v-else-if="busy" class="panel line" role="status">
      <LoaderCircle class="animate-spin"/>正在计算两组结果，首次加载模型可能稍久。
      <button class="reset" @click="clear">取消</button>
    </div>
    <div v-else-if="error" class="panel line" role="alert">{{error}}<button class="reset" @click="run">重试</button></div>
    <template v-else-if="trace">
      <div v-if="dirty" role="status" class="line noticeBox">下方仍为上一次结果。<button @click="run" :disabled="!text.trim()">重新运行 <ArrowRight :size="16"/></button></div>
      <div class="panel">
        <div class="line heading"><h2>查询处理</h2><small>{{trace.count}} 个片段 · {{trace.elapsed_ms.toFixed(1)}} ms</small></div>
        <div class="queryline">
          <span>{{trace.query}}</span>
          <template v-if="trace.rewritten&&trace.query!==trace.rewritten"><ArrowRight :size="16"/><span class="accent">{{trace.rewritten}}</span></template>
          <small v-else>{{ranWith.rewrite?'保留原问题':'未启用改写'}}</small>
        </div>
        <div class="tokens"><small>检索词</small><span v-for="(word,i) in trace.terms" :key="i">{{word}}</span><small v-if="!trace.terms.length">无有效词项</small></div>
        <div v-if="trace.removed.length" class="tokens removed"><small>已过滤</small><span v-for="(word,i) in trace.removed" :key="i">{{word}}</span></div>
        <small class="method">{{trace.reranker}}
          <template v-if="ranWith.rerank && trace.rerank_stats && !trace.warning">
            · 计算 {{trace.rerank_stats.computed}} 批 · 复用 {{trace.rerank_stats.hits}} 批 · 跳过 {{trace.rerank_stats.skipped}} 批
          </template>
        </small>
        <p v-if="trace.warning || trace.control_warning" class="warning">{{trace.warning || trace.control_warning}}</p>
        <div class="line noticeBox">
          <strong>实验路径</strong> 召回 {{trace.candidates.length}}
          <template v-if="trace.shortlisted!=null"> → 重排名单 {{trace.shortlisted}}</template>
          → 初选 {{trace.before_strict}} → 返回 {{trace.results.length}}
        </div>
        <p v-if="target" class="method">目标《{{target}}》 · 对照{{rank(trace.baseline)}} → 实验{{rank(trace.results)}}
          <span v-if="!trace.results.some(h=>h.name===target)"> · {{trace.candidates.find(h=>h.name===target)?.reason || '未进入召回集合'}}</span>
        </p>
      </div>
      <div class="comparison">
        <div v-for="(group,idx) in groups" :key="idx" class="panel result" :class="{current:idx===1}">
          <div class="line heading"><h2>{{group.title}} <span>{{group.list.length}}</span></h2><small>{{group.note}}</small></div>
          <p v-if="!group.list.length" class="empty">未找到符合条件的片段</p>
          <div class="hit" v-for="(hit,i) in group.list" :key="i">
            <div class="line"><b>{{i+1}}</b><div class="name">{{hit.name}}</div><small>{{position(hit)}}</small></div>
            <div class="meter"><small>余弦</small><div><div :style="{width:width(hit.cosine)}"></div></div>{{hit.cosine.toFixed(3)}}<small>BM25　{{hit.bm25.toFixed(2)}}</small></div>
            <p class="evidence">{{hit.body}}</p>
            <small v-if="hit.matched?.length">匹配词　{{hit.matched.join('、')}}</small>
          </div>
        </div>
      </div>
      <div class="panel candidates">
        <div class="line heading"><h2>候选明细</h2><small>展开查看各项得分和原文</small></div>
        <p v-if="!trace.candidates.length">没有可展示的候选片段。</p>
        <details v-for="(hit,i) in trace.candidates" :key="i">
          <summary>
            <ChevronDown :size="16"/>
            <div class="name">{{hit.name}}<small>{{position(hit)}}</small></div>
            <span :class="hit.reason?'excluded':'accent'">{{hit.reason||'入选'}}</span>
          </summary>
          <div class="scores">
            <span>向量排名 {{hit.vector_rank??'—'}} · 词法排名 {{hit.lexical_rank??'—'}} · 融合初排 {{hit.fusion_rank??'—'}}</span>
            <span>余弦 {{hit.cosine.toFixed(3)}}</span><span>BM25 {{hit.bm25.toFixed(3)}}</span>
            <span v-if="hit.fusion_score!=null">{{ranWith.fusion==='rrf'?'RRF':'加权融合'}} {{hit.fusion_score.toFixed(5)}}</span>
            <span v-if="hit.cross!=null">交叉编码 {{hit.cross.toFixed(3)}}</span>
            <span>排序分 {{hit.score.toFixed(4)}}</span>
          </div>
          <small>匹配词　{{hit.matched?.join('、')||'无'}}</small>
          <p class="evidence">{{hit.body}}</p>
        </details>
        <small class="method">分数用于比较同一次检索中的候选，不能作为答案正确率。</small>
      </div>
    </template>
  </section>
</template>

<style scoped>
.lab{padding:32px 0;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.line,h1,.tabs,.search,.examples,.queryline,.tokens,.meter,summary,.scores{display:flex;align-items:center;gap:10px}
.line,.examples,.queryline,.tokens,.scores{flex-wrap:wrap}
.heading{justify-content:space-between}
h1{font-size:26px;letter-spacing:0}
h1 svg,.accent,output,.reset,.noticeBox button{color:var(--brand)}
.panel{min-width:0;border:1px solid var(--line);padding:20px 22px;border-radius:16px;margin-top:18px}
.tabs{background:var(--panel);padding:4px;border-radius:10px;gap:3px}
button{font-size:13px;gap:6px}
button:disabled{opacity:.6;cursor:default}
.tabs button{padding:5px 12px;color:var(--sub);border-radius:7px}
.tabs button[aria-pressed=true]{background:var(--bg);color:var(--brand);box-shadow:0 1px 5px #44359218}
.lab :is(button,select,input,summary):focus-visible{outline:2px solid var(--brand);outline-offset:2px}
.lab :is(input,select){min-width:0;accent-color:var(--brand)}
.lab select,.lab input[type=search]{position:static;opacity:1;padding:10px 12px;background:var(--bg);border:1px solid var(--line);border-radius:9px}
.lab select{width:auto;max-width:100%;font-size:13px;text-overflow:ellipsis;padding:8px 10px}
.search{margin-top:14px}
.lab input[type=search]{flex:1;font-size:15px}
.primary{flex:none;min-height:44px}
.examples{gap:6px;margin-top:12px}
.examples button{background:var(--panel);font-size:12px;padding:5px 9px;border-radius:7px;text-align:left}
.examples button:hover{background:var(--tint)}
.tuning{border-top:1px solid var(--line);padding-top:13px;margin-top:16px}
.flip,details[open] summary svg{transform:rotate(180deg)}
.reset{margin-left:auto}
.settings,.comparison{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px}
.settings{grid-template-columns:repeat(3,minmax(0,1fr));margin:18px 0}
.lab label{cursor:pointer;max-width:none;background:none;padding:0}
.settings label{display:grid;grid-template-columns:1fr auto;align-content:space-between;min-width:0}
.settings :is(input,select){width:100%;grid-column:1/-1;min-height:25px}
.noticeBox{margin-top:16px;background:var(--tint);padding:12px;border-radius:10px}
.queryline,.tokens,.method{margin-top:12px}
.tokens{gap:6px}
.tokens span,.scores span{background:var(--tint);color:var(--brand);font-size:12px;border-radius:5px;padding:3px 8px}
.removed span,.scores span{background:var(--panel);color:var(--sub)}
.removed span{text-decoration:line-through}
.warning,[role=alert]{color:#b96d13}
.current{border-color:color-mix(in srgb,var(--brand) 40%,var(--line))}
h2 span{font-size:14px;color:var(--sub);margin-left:4px}
.empty{text-align:center;font-size:13px;padding:24px 0}
.hit,details{border-top:1px solid var(--line);margin-top:12px}
.hit{padding-top:14px}
.name{font-weight:600;flex:1;min-width:0}
.hit b{height:25px;width:25px;border-radius:7px;font-size:12px}
.meter{margin-top:10px;font-size:12px}
.meter>div{background:var(--panel);height:7px;flex:1;border-radius:5px;overflow:hidden}
.meter>div>div{height:100%;border-radius:5px;background:#a2adc8}
.current .meter>div>div{background:#836cfb}
.evidence{color:var(--text);white-space:pre-wrap;line-height:1.8;font-size:13px;margin:10px 0}
summary{list-style:none;cursor:pointer;padding-top:12px}
summary span{font-size:13px;max-width:48%}
.excluded{color:var(--sub)}
.scores{margin:12px 0}
@media(max-width:1050px){.settings{grid-template-columns:repeat(2,minmax(0,1fr))}.panel{padding:16px}}
@media(max-width:900px){.comparison{grid-template-columns:minmax(0,1fr);gap:0}}
@media(max-width:600px){
  .lab{padding-top:20px}
  .settings{grid-template-columns:1fr}
  .search{flex-direction:column;align-items:stretch}
  .lab input[type=search]{width:100%;font-size:16px}
  .lab select{width:100%}
  .line{gap:7px}
  .tuning small{order:3;width:100%}
}
</style>
