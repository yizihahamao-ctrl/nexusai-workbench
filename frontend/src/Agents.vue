<script setup lang="ts">
import {computed,ref,nextTick,onMounted,onUnmounted} from 'vue'
import {Workflow,Play,Download,Trash2,Check,LoaderCircle,FileSpreadsheet,Upload,Square,ArrowUpRight,TriangleAlert} from 'lucide-vue-next'
import MarkdownIt from 'markdown-it'
const props=defineProps<{api:(path:string,init?:RequestInit)=>Promise<any>,uid:number,enabled:boolean,docs:{id:number,name:string}[]}>()
const emit=defineEmits(['expired','locate'])
const md=new MarkdownIt({html:false,breaks:true}).disable(['image','link','autolink'])
const sample='时间,设备温度 (°C)\n09:00,42\n10:00,48\n11:00,56\n12:00,63\n13:00,67\n14:00,59\n15:00,52'
const examples=[
 {name:'温度告警',goal:'分析设备温度变化，核对温度告警记录要求'},
 {name:'相邻突变',goal:'分析设备温度突变，找出相邻记录变化最大的位置'}
]
const goal=ref(examples[0].goal),raw=ref(sample),limit=ref<number|''>(60)
const draft=ref(''),viewedGoal=ref(''),loadingPast=ref(false),selectedId=ref<number>()
function chooseGoal(value:string){
 if(goal.value.trim()&&!examples.some(e=>e.goal===goal.value))draft.value=goal.value
 goal.value=value
}
const knowledge=ref(true),cloud=ref(false),busy=ref(false),error=ref(''),file=ref<HTMLInputElement>()
const titles:Record<string,string>={plan:'任务规划',analyze:'数据统计',changes:'相邻变化',check:'超限检查',retrieve:'知识检索',write:'生成报告'}
const hints:Record<string,string>={analyze:'MCP · summarize_series',changes:'MCP · analyze_changes',check:'MCP · check_limit',retrieve:'BM25 + 语义检索',plan:'校验输入并选择工具',write:'Markdown 报告'}
type Source={name:string,doc:number,part:number,page:number|null,body:string}
type EventRow={
 step:string,detail:string,ms:number,report?:string,stats?:{mean:number,high:number,count:number},
 plan_steps?:string[],attempts?:number,status?:'ok'|'warning',warning?:string,
 changes?:{start:string,end:string,first:number,last:number,delta:number,absolute:number},
 alerts?:{limit:number,count:number,labels:string[]},sources?:Source[],
 verification?:{status:'local'|'checked'|'warning',warnings:string[]}
}
const events=ref<EventRow[]>([]),history=ref<{id:number,goal:string,created:string}[]>([])
const report=computed(()=>events.value.find(e=>e.report)?.report)
const stats=computed(()=>events.value.find(e=>e.stats)?.stats)
const find=(key:string)=>events.value.find(e=>e.step===key)
const steps=computed(()=>{
 // 规划返回后只认服务端路由；旧版历史记录按保存的事件顺序回放。
 const plan=find('plan')?.plan_steps
 if(plan?.length)return plan
 if(report.value)return events.value.map(e=>e.step)
 return Object.keys(titles).filter(k=>(k!=='changes'||goal.value===examples[1].goal)&&(k!=='check'||limit.value!=='')&&(k!=='retrieve'||knowledge.value))
})
const changes=computed(()=>find('changes')?.changes)
const warnings=computed(()=>[...new Set(events.value.flatMap(e=>e.status==='warning'&&e.warning?[e.warning]:[]))])
// 只展示生成时的快照，避免当前表单中的阈值和旧报告混用。
const alerts=computed(()=>find('check')?.alerts)
const verification=computed(()=>find('write')?.verification)
const sources=computed(()=>(find('retrieve')?.sources??[]).map(source=>({
 source,available:props.docs.some(d=>d.id===source.doc&&d.name===source.name)
})))
let controller:AbortController|undefined
onUnmounted(()=>controller?.abort())
async function load(){history.value=await props.api('reports')}
onMounted(()=>load().catch(()=>error.value='无法加载历史报告'))
async function upload(){
 const item=file.value?.files?.[0];if(!item)return
 file.value!.value=''
 if(item.size>400000){error.value='文件过大，请选择 10 万字符以内的 CSV';return}
 try{
  raw.value=new TextDecoder('utf-8',{fatal:true}).decode(await item.arrayBuffer())
  error.value='';limit.value='';events.value=[];goal.value='分析数据变化和峰值';knowledge.value=false;cloud.value=false
  selectedId.value=undefined;viewedGoal.value='';draft.value=''
 }catch{error.value='请上传 UTF-8 编码的 CSV'}
}
async function run(){
 if(busy.value||loadingPast.value)return
 selectedId.value=undefined;viewedGoal.value=goal.value
 error.value='';events.value=[];busy.value=true;controller=new AbortController()
 try{
  const r=await fetch('/api/agents/run',{method:'POST',signal:controller.signal,
   headers:{'Content-Type':'application/json','X-Workspace':String(props.uid)},
   body:JSON.stringify({goal:goal.value,csv_text:raw.value,limit:limit.value===''?null:limit.value,knowledge:knowledge.value,cloud:cloud.value})})
  if(r.status===401){emit('expired');return}
  if(!r.ok||!r.body){const msg=(await r.json()).detail;throw Error(typeof msg==='string'?msg:'请检查输入长度及上限')}
  const reader=r.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer='',saved=false
  while(true){
   const chunk=await reader.read()
   if(chunk.done)break
   const lines=(buffer+chunk.value).split('\n')
   buffer=lines.pop()!
   for(const line of lines){
    const row=JSON.parse(line)
    if(row.error)throw Error(row.error)
    if(row.id){saved=true;selectedId.value=row.id}
    else events.value.push(row)
   }
  }
  if(!saved)throw Error('连接中断，请检查历史报告')
  await load()
 }catch(e){error.value=controller?.signal.aborted?'已停止':e instanceof Error?e.message:'执行失败'}
 finally{busy.value=false}
}
async function past(id:number,remove=false){
 if(busy.value||loadingPast.value)return
 loadingPast.value=true
 try{
  if(remove){
   if(!confirm('删除这份报告及其保存的摘录？'))return
   await props.api('reports/'+id,{method:'DELETE'})
   if(id===selectedId.value){events.value=[];selectedId.value=undefined;viewedGoal.value=''}
   await load()
  }else{
   events.value=await props.api('reports/'+id);error.value=''
   selectedId.value=id;viewedGoal.value=history.value.find(item=>item.id===id)?.goal||''
   await nextTick()
   document.querySelector('.agents .result')?.scrollIntoView({behavior:'smooth'})
  }
 }catch{error.value='无法操作此报告'}
 finally{loadingPast.value=false}
}
function download(){
 const a=document.createElement('a')
 a.href=URL.createObjectURL(new Blob([report.value||''],{type:'text/markdown;charset=utf-8'}))
 a.download='NexusAI-分析报告.md';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
</script>
<template>
<section class="agents">
<h1><Workflow/>智能体工作台</h1>
<p>从两列数据生成分析报告，可结合知识库查找相关记录。</p>
<div class="columns">
<form @submit.prevent="run">
<fieldset :disabled="busy||loadingPast">
<h2>分析任务</h2>
<label for="goal">任务目标</label>
<textarea id="goal" class="field" v-model="goal" maxlength="300" required/>
<div class="goal-examples" role="group" aria-label="任务目标示例">
 <small>示例</small>
 <button type="button" v-for="ex in examples" :key="ex.name" :aria-pressed="goal===ex.goal" @click="chooseGoal(ex.goal)">{{ex.name}}</button>
 <button type="button" v-if="draft&&examples.some(ex=>ex.goal===goal)" @click="goal=draft">恢复自定义目标</button>
</div>
<div class="flex justify-between"><label for="series">CSV 数据</label><button type="button" @click="file?.click()"><Upload :size="15"/>导入文件</button></div>
<input hidden type="file" ref="file" accept=".csv" @change="upload"/>
<textarea id="series" class="field" maxlength="100000" v-model="raw" required/>
<small>{{raw===sample?'当前为 AgentPV 模拟数据。':''}}首行为表头，两列分别为标签和数值，最多 1000 行。</small>
<label for="limit">检查上限（可选）</label>
<input id="limit" class="field" type="number" step="any" v-model="limit" placeholder="留空跳过超限检查"/>
<label><input type="checkbox" v-model="knowledge"/>检索我的知识库</label>
<label><input type="checkbox" v-model="cloud" :disabled="!enabled"/>DeepSeek 分析与编辑</label>
<small>{{cloud?'将发送目标、汇总值、部分标签和命中片段，可能产生费用。':enabled?'当前仅使用本地统计与模板。':'未配置密钥，使用本地统计与模板。'}}</small>
</fieldset>
<p role="alert" v-if="error">{{error}}</p>
<button class="primary" v-if="!busy" :disabled="loadingPast||!goal.trim()||!raw.trim()"><Play/>运行任务</button>
<button v-else type="button" class="primary" @click="controller?.abort()"><Square/>停止</button>
</form>
<div class="trace">
<div class="flex items-center justify-between"><h2>执行流程</h2><small>{{events.length}} / {{steps.length}} 步</small></div>
<small class="trace-goal" v-if="viewedGoal">本次任务 · {{viewedGoal}}</small>
<div v-for="(s,i) in steps" :key="s" class="node" :data-step="s" :data-status="find(s)?.status" :class="{done:find(s)}">
<b><TriangleAlert v-if="find(s)?.status==='warning'"/><Check v-else-if="find(s)"/><LoaderCircle v-else-if="busy&&i===events.length" class="animate-spin"/><template v-else>{{i+1}}</template></b>
<div class="grow min-w-0">{{titles[s]||s}} <span class="attempts" v-if="find(s)?.attempts">尝试 {{find(s)?.attempts}} 次</span>
 <small>{{find(s)?.detail||hints[s]}}</small>
 <small v-if="find(s)?.warning" class="node-warning">{{find(s)?.warning}}</small>
</div>
<small v-if="find(s)">{{find(s)?.ms}} ms</small>
</div>
<div v-if="stats" class="stats"><div><small>记录数</small>{{stats.count}}</div><div><small>均值</small>{{+stats.mean.toPrecision(6)}}</div><div><small>峰值</small>{{stats.high}}</div></div>
<div class="history"><h2>历史报告</h2><small v-if="!history.length">完整执行后会自动保存到当前账号。</small>
<div v-for="h in history" :key="h.id" class="row"><button class="min-w-0 grow" :disabled="busy||loadingPast" :aria-current="selectedId===h.id" @click="past(h.id)"><FileSpreadsheet/><span class="truncate">{{h.goal}}</span></button><button title="删除报告" :disabled="busy||loadingPast" @click="past(h.id,true)"><Trash2/></button></div></div>
</div></div>
<div class="result" v-if="report">
 <button @click="download"><Download/>下载 Markdown</button>
 <div v-if="warnings.length" class="report-warning" role="status">
  部分步骤未完成，报告仅包含可用结果。
  <ul><li v-for="message in warnings" :key="message">{{message}}</li></ul>
 </div>
 <div v-if="changes" class="report-changes">
  <div><small>最大相邻变化</small><span>{{changes.delta>0?'+':''}}{{+changes.delta.toPrecision(6)}}</span></div>
  <div><small>起点 · {{changes.start}}</small>{{changes.first}}</div>
  <div><small>终点 · {{changes.end}}</small>{{changes.last}}</div>
 </div>
 <div v-if="alerts" class="report-alerts">
  <span>上限 {{alerts.limit}}</span><span>超限 {{alerts.count}} 次</span>
  <small v-if="alerts.labels.length">{{alerts.count>5?'前 5 个标签':'超限标签'}}　{{alerts.labels.slice(0,5).join('、')}}</small>
 </div>
 <div v-if="verification" class="verification" :data-status="verification.status">
  <template v-if="verification.status==='warning'">
   模型解读未通过检查，已隐藏。请核对工具统计与原文。
   <ul><li v-for="(message,i) in verification.warnings" :key="i">{{message}}</li></ul>
  </template>
  <template v-else-if="verification.status==='checked'">模型解读仅通过数字和引用格式初筛，请对照原文核实结论。</template>
  <template v-else>本地模板报告，未调用模型。</template>
 </div>
 <div v-if="sources.length" class="report-sources">
  <small>报告依据 · 点击查看原文</small>
  <button v-for="({source,available},i) in sources" :key="i" :disabled="!available" @click="emit('locate',source)">
   <b>{{i+1}}</b>
   <span>{{source.name}}<small>{{source.page?'第 '+source.page+' 页 · ':''}}片段 {{source.part}}{{available?'':' · 原文已删除'}}</small></span>
   <ArrowUpRight v-if="available" :size="16"/>
  </button>
 </div>
 <div class="markdown" v-html="md.render(report)"></div>
</div>
</section>
</template>
<style scoped>
.agents{padding:34px 0}
.agents h1{display:flex;align-items:center;gap:12px;font-size:26px;margin-bottom:6px}
.agents svg{color:var(--brand)}
.columns{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin:26px 0;align-items:start}
form,.trace,.result{border:1px solid var(--line);border-radius:18px;padding:23px;min-width:0}
fieldset{min-width:0}
label{max-width:none;background:none;padding:0;margin:12px 0 6px}
.field{margin:0;font-size:14px;outline-color:var(--brand)}
#goal{height:68px}
.goal-examples{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:4px}
.goal-examples button,.attempts{font-size:12px;padding:4px 7px;background:var(--panel);color:var(--sub);border-radius:7px}
.goal-examples button:hover,.goal-examples button[aria-pressed=true]{background:var(--tint);color:var(--brand)}
#series{height:122px;font:13px/1.55 monospace;background:var(--panel)}
input{accent-color:var(--brand)}
.primary{width:100%;margin-top:18px}
.primary svg{color:white}
button:disabled{opacity:.55}
.node{display:flex;align-items:center;gap:13px;padding:17px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.node>small{flex:none}
.trace-goal{margin-top:8px;overflow-wrap:anywhere}
.attempts{display:inline-block;padding-block:1px}
.done b,.done svg{background:#dcf9ef;color:#148363}
.node[data-status=warning] b,.node[data-status=warning] svg{background:#fff1db;color:#985309}
.node-warning{color:var(--text)}
.stats{display:flex;justify-content:space-around;gap:6px;background:var(--panel);padding:14px;border-radius:12px;margin-top:14px;font-size:18px;overflow-wrap:anywhere}
.history{margin-top:26px;max-height:260px;overflow:auto}
.history h2{margin-bottom:10px}
.history button[aria-current=true]{color:var(--brand)}
.result>button{color:var(--brand);margin-bottom:14px}
.result{overflow-wrap:anywhere}
.report-changes{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;background:var(--panel);padding:12px;border-radius:10px;margin-bottom:10px;font-variant-numeric:tabular-nums}
.report-changes span{font-weight:600;color:var(--brand)}
.report-warning{padding:10px 14px;border-left:3px solid #ef9b36;background:var(--panel);font-size:13px;margin-bottom:12px}
.report-warning ul{list-style:disc;padding-left:18px}
.report-alerts{display:flex;align-items:center;flex-wrap:wrap;gap:8px 16px;background:var(--panel);padding:12px;border-radius:10px;margin-bottom:10px}
.report-alerts span{font-weight:600;font-variant-numeric:tabular-nums}
.report-alerts small{min-width:0}
.verification{font-size:13px;color:var(--sub);margin-bottom:14px}
.verification[data-status=warning]{border-left:3px solid #ef9b36;background:var(--panel);color:var(--text);padding:10px 14px}
.verification ul{list-style:disc;padding-left:18px}
.report-sources{display:grid;gap:6px;margin-bottom:20px}
.report-sources button{border:1px solid var(--line);border-radius:10px;text-align:left;min-width:0;padding:9px 12px}
.report-sources button:disabled{cursor:default;color:var(--sub);opacity:1}
.report-sources button:not(:disabled):hover{border-color:var(--brand)}
.report-sources span{min-width:0;flex:1;overflow-wrap:anywhere}
.report-sources b{height:26px;width:26px;font-size:12px}
[role=alert]{color:#dc5555;margin-top:10px}
@media(max-width:980px){.columns{grid-template-columns:minmax(0,1fr)}}
@media(max-width:500px){.report-changes{grid-template-columns:repeat(2,minmax(0,1fr))}.report-changes>div:first-child{grid-column:1/-1}.node{gap:8px}}
</style>
