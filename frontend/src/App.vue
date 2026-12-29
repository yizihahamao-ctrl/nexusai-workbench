<script setup lang="ts">
import {ref,computed,nextTick,onMounted} from 'vue'
import {ElMessage} from 'element-plus'
import {LayoutDashboard,MessagesSquare,LibraryBig,Plus,PanelLeft,Sun,Moon,Settings2,MessageSquare,ArrowUp,Paperclip,ChevronDown,ArrowUpRight,FileText,UploadCloud,Search,TextSearch,Trash2,ArrowRight,BookOpen,Eye,EyeOff,LogOut,X,Sparkles,FolderOpen,History} from 'lucide-vue-next'
import MarkdownIt from 'markdown-it'
const md=new MarkdownIt({html:false,breaks:true}).disable(['image','link','autolink'])
const enabled=ref(false),mode=ref('local'),pending=ref(''),partial=ref(''),failure=ref('')
const ai=computed(()=>mode.value!=='local')
const controller=ref<AbortController>()
import Benchmark from './Benchmark.vue'
import RetrievalLab from './RetrievalLab.vue'
import {FlaskConical} from 'lucide-vue-next'
import {ChartNoAxesCombined} from 'lucide-vue-next'
import Agents from './Agents.vue'
import Wave from './Wave.vue'
type Doc={id:number,name:string}
type Source={name:string,doc:number,part:number,page:number|null,body:string,cosine?:number,bm25?:number}
const citation=ref<Source>(),highlight=ref<HTMLElement>()
const docMode=computed(()=>!ai.value||mode.value==='rag')
const paid=computed(()=>['deepseek','rag'].includes(mode.value))
const contextText=computed(()=>{
 const text=preview.value?.content||'',src=citation.value
 if(!src)return [text,'','']
 const start=src.page?text.split('\f').slice(0,src.page-1).join('\f').length+(src.page>1?1:0):0
 const i=text.indexOf(src.body,start)
 return i<0?[text,'','']:[text.slice(0,i),src.body,text.slice(i+src.body.length)]
})
type Chat={id:number,title:string,time:string,messages:{question:string,answer:string,scope:string,sources?:Source[],citation_warning?:string,mode?:string,usage?:{prompt_tokens:number,completion_tokens:number,total_tokens:number}}[]}
const docs=ref<Doc[]>([]),chats=ref<Chat[]>([]),current=ref<number>(),scope=ref<number>()
const active=computed(()=>chats.value.find(c=>c.id===current.value))
const nav=[['工作台',LayoutDashboard],['智能体',Sparkles],['知识库',LibraryBig],['检索实验室',FlaskConical],['对话记录',MessagesSquare],['评测中心',ChartNoAxesCombined]] as const
const page=ref('工作台'),input=ref(''),filter=ref(''),busy=ref(false),ready=ref(false)
const dark=ref(localStorage.theme==='dark'),side=ref(innerWidth>760),name=ref('')
const account=ref<{id:number,username:string}>(),checking=ref(true),registering=ref(false)
const invite=ref(''),username=ref(''),password=ref(''),repeat=ref(''),error=ref(''),visible=ref(false)
const channel=new BroadcastChannel('nexus-auth')
channel.onmessage=()=>location.reload()
const tokens=computed(()=>active.value?.messages.reduce((sum,m)=>sum+(m.usage?.total_tokens||0),0))
function reset(){
 mode.value='local';failure.value='';enabled.value=false
 dialog.value?.close();preview.value=undefined;docs.value=[];chats.value=[]
 account.value=undefined;ready.value=false;name.value='';go('工作台')
}
async function authenticate(){
 if(busy.value)return
 error.value=''
 if(registering.value){
  const value=password.value
  const size=Array.from(value).length
  if(size<8||size>128||!/[a-zA-Z]/.test(value)||!/[0-9]/.test(value)){
   error.value='密码需为 8–128 个字符，且同时包含英文字母和数字'
   return
  }
  if(value!==repeat.value){error.value='两次密码不一致';return}
 }
 busy.value=true
 try{
  await api(registering.value?'register':'login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:username.value,password:password.value,invite:registering.value?invite.value:undefined})})
  invite.value=password.value=repeat.value='';visible.value=false;registering.value=false
  await refresh();channel.postMessage('change')
 }catch(e){error.value=e instanceof Error?e.message:'连接失败'}
 finally{busy.value=false}
}
function logout(){
 run(async()=>{await api('logout',{method:'POST'});reset();username.value='';channel.postMessage('change')})
}
const file=ref<HTMLInputElement>(),box=ref<HTMLTextAreaElement>(),dialog=ref<HTMLDialogElement>(),end=ref<HTMLElement>()
const preview=ref<Doc & {content:string}>()
const home=computed(()=>page.value==='工作台'),talk=computed(()=>page.value==='智能对话')
const greeting=new Date().getHours()<6?'夜深了':new Date().getHours()<12?'上午好':new Date().getHours()<18?'下午好':'晚上好'
function go(p:string){
 if(pending.value)return
 failure.value=''
 if(p==='智能体')mode.value='local'
 page.value=p;filter.value='';if(innerWidth<=760)side.value=false
 if(p==='工作台'){current.value=undefined;scope.value=undefined;input.value=''}
}
function openChat(id?:number,doc?:number,prompt=''){
 if(pending.value)return
 const last=chats.value.find(c=>c.id===id)?.messages.at(-1)?.mode
 mode.value=doc!==undefined||!last||last==='rag'||(!enabled.value&&last==='deepseek')?'local':last
 current.value=id;scope.value=doc;input.value=prompt;go('智能对话')
 nextTick(()=>{end.value?.scrollIntoView();box.value?.focus()})
}
function localStorageSave(n:string){localStorage.setItem("nickname:"+account.value?.id,n)}
function theme(){dark.value=!dark.value;localStorage.theme=dark.value?'dark':'light'}
async function api(path:string,init?:RequestInit){
 const headers=new Headers(init?.headers)
 if(account.value)headers.set('X-Workspace',String(account.value.id))
 const r=await fetch('/api/'+path,{...init,headers})
 if(r.status===401&&account.value)reset()
 if(!r.ok)throw Error((await r.json()).detail||'请求失败')
 return r.json()
}
async function run(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true
 try{await fn()}catch(e){ElMessage.error(e instanceof Error?e.message:'请求失败')}
 finally{busy.value=false}
}
async function refresh(){
 const data=await api('state')
 if(!account.value)name.value=localStorage.getItem('nickname:'+data.user.id)||data.user.username
 enabled.value=data.enabled;account.value=data.user;docs.value=data.docs;chats.value=data.chats;ready.value=true
}
onMounted(async()=>{
 try{await refresh()}catch(e){if(e instanceof Error&&e.message!=='请重新登录')error.value='连接失败，请检查服务后重试'}
 finally{checking.value=false}
})
async function generate(){
 const text=input.value.trim(),selected=mode.value
 const abort=new AbortController()
 controller.value=abort
 go('智能对话');pending.value=text;partial.value='';input.value=''
 try{
  const response=await fetch('/api/stream',{method:'POST',signal:abort.signal,
    headers:{'Content-Type':'application/json','X-Workspace':String(account.value!.id)},
    body:JSON.stringify({text,mode:selected,doc:selected==='rag'?scope.value:undefined,chat:current.value})})
  if(response.status===401){pending.value='';reset();return}
  if(!response.ok||!response.body)throw Error((await response.json()).detail||'请求失败')
  const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer='',id:number|undefined
  while(true){
   const chunk=await reader.read()
   if(chunk.done)break
   const events=(buffer+chunk.value).split('\n\n')
   buffer=events.pop()!
   for(const event of events){
    if(!event.startsWith('data: '))continue
    const data=JSON.parse(event.slice(6))
    if(data.error)throw Error(data.error)
    if(data.id)id=data.id
    if(data.delta){partial.value+=data.delta;nextTick(()=>end.value?.scrollIntoView({block:'nearest'}))}
   }
  }
  if(!id)throw Error('回复中断，请重试')
  await refresh();pending.value='';openChat(id,selected==='rag'?scope.value:undefined)
  mode.value=selected
 }catch(e){
  if(account.value){
   input.value=text
   failure.value=abort.signal.aborted?'已停止生成':e instanceof Error?e.message:'请求失败'
  }
 }finally{pending.value='';partial.value='';controller.value=undefined}
}
function send(){
 if(!input.value.trim()||busy.value||(paid.value&&!enabled.value))return
 if(ai.value){run(generate);return}
 run(async()=>{
 const result=await api('chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:input.value,chat:current.value,doc:scope.value})})
 await refresh();openChat(result.id,scope.value)
 })
}
function upload(){
 const f=file.value?.files?.[0];if(!f)return
 file.value!.value=''
 if(f.size>5242880){ElMessage.error('文件不能超过 5 MB');return}
 run(async()=>{
 const body=new FormData();body.append('file',f)
 const data=await api('docs',{method:'POST',body});await refresh()
 if(home.value||talk.value)scope.value=data.id
 ElMessage.success('文档已保存到知识库')
 })
}
function remove(kind:string,id:number){
 if(!confirm(kind==='docs'?'删除文档？历史对话中的摘录将保留。':'删除这条对话？'))return
 run(async()=>{await api(kind+'/'+id,{method:'DELETE'});await refresh()
 if(kind==='docs'&&scope.value===id)scope.value=undefined})
}
function locate(s:Source){
 run(async()=>{
  const doc=await api('docs/'+s.doc)
  if(doc.name!==s.name||!doc.content.includes(s.body))throw Error('原文已变更')
  preview.value=doc;citation.value=s;dialog.value?.showModal()
  await nextTick();highlight.value?.scrollIntoView({block:'center'})
 })
}
function show(d?:Doc){
 citation.value=undefined
 run(async()=>{preview.value=d?await api('docs/'+d.id):undefined;dialog.value?.showModal()})
}
const shortcuts=[
 {icon:UploadCloud,title:'上传文档',desc:'导入 PDF、TXT 或 MD',action:()=>file.value?.click()},
 {icon:TextSearch,title:'文档摘要',desc:'快速摘录文档开头',action:()=>openChat(undefined,scope.value??docs.value[0]?.id,'摘要')},
 {icon:Search,title:'知识检索',desc:'语义与关键词混合检索',action:()=>openChat()}
]
</script>
<template>
<div class="shell flex" :class="{dark}">
<div v-if="checking" class="m-auto">正在连接工作台…</div>
<main v-else-if="!account" class="auth">
<div class="intro">
<div class="logo"><svg width="33" height="33" viewBox="0 0 36 36"><path fill="#6346fb" d="M2 31V8Q2 3 7 3H12L25 21V3H34V28Q34 33 29 33H24L11 15V31Z"/><path fill="#aa9bff" d="M2 31V8L11 15V31ZM25 21V3H34V28Z"/></svg>NexusAI</div>
<div class="slogan"><h1>你的知识工作台</h1><p>整理文档、检索原文，随时继续上次的对话。</p></div>
<Wave/>
</div>
<form @submit.prevent="authenticate">
<h1>{{registering?'创建账号':'登录 NexusAI'}}</h1>
<p>{{registering?'注册后即可使用独立的文档库和对话记录。':'使用本机账号进入个人工作空间。'}}</p>
<label for="username">用户名</label>
<input id="username" autocomplete="username" v-model.trim="username" maxlength="24" required placeholder="2–24 个汉字、字母、数字或下划线">
<label for="password">密码</label>
<div class="pass"><input id="password" v-model="password" :type="visible?'text':'password'" :autocomplete="registering?'new-password':'current-password'" required :placeholder="registering?'至少 8 位，包含英文字母和数字':'请输入密码'">
<button type="button" :title="visible?'隐藏密码':'显示密码'" @click="visible=!visible"><EyeOff v-if="visible"/><Eye v-else/></button></div>
<template v-if="registering"><label for="repeat">确认密码</label><input id="repeat" v-model="repeat" type="password" autocomplete="new-password" required placeholder="再次输入密码"><label for="invite">邀请码（仅受邀部署需要）</label><input id="invite" v-model="invite" type="password" autocomplete="off" placeholder="本机默认留空"></template>
<div role="alert">{{error}}</div>
<button class="primary" :disabled="busy">{{busy?'正在连接…':registering?'注册并进入工作台':'登录'}}<ArrowRight/></button>
<div class="switch">{{registering?'已有账号？':'首次使用？'}}<button type="button" @click="registering=!registering;error=invite=password=repeat='';visible=false">{{registering?'返回登录':'创建账号'}}</button></div>
</form>
</main>
<template v-else>
<input hidden type="file" ref="file" accept=".pdf,.txt,.md" @change="upload">
<div class="mask" v-if="side" @click="side=false"></div>
<aside v-if="side" class="flex flex-col">
<button class="logo" @click="go('工作台')"><svg width="33" height="33" viewBox="0 0 36 36"><path fill="#6346fb" d="M2 31V8Q2 3 7 3H12L25 21V3H34V28Q34 33 29 33H24L11 15V31Z"/><path fill="#aa9bff" d="M2 31V8L11 15V31ZM25 21V3H34V28Z"/></svg>NexusAI</button>
<button class="primary new" @click="openChat()"><Plus/>新建对话</button>
<button v-for="[label,icon] in nav" :key="label" class="nav" :class="{selected:page===label}" @click="go(label)"><component :is="icon"/>{{label}}</button>
<div class="recent">最近对话</div>
<div class="grow overflow-auto">
<button class="nav" v-for="c in chats.slice(0,12)" :key="c.id" @click="openChat(c.id)" :class="{selected:talk&&current===c.id}"><MessageSquare :size="16"/><span class="truncate">{{c.title}}</span></button>
<p v-if="!chats.length" class="emptySide">暂无对话记录</p>
</div>
<button class="profile" @click="show()"><b>{{name.slice(-2)}}</b><div class="grow text-left truncate">{{name}}<small>个人工作空间</small></div><Settings2/></button>
</aside>
<main class="flex flex-col flex-1 min-w-0">
<header><button title="切换侧栏" @click="side=!side"><PanelLeft/></button><i></i>{{page}}
<span class="grow"></span><button v-if="!ready" @click="run(refresh)">重新连接</button><small v-else class="status"><em/>{{page==='检索实验室'?'本地实验':page==='评测中心'?'本机评测':page==='智能体'?'工作流':mode==='rag'?'知识问答':mode==='deepseek'?'DeepSeek':mode==='demo'?'离线演示':'本地模式'}}</small><button title="切换主题" @click="theme"><Sun v-if="dark"/><Moon v-else/></button></header>
<div class="scroll grow overflow-auto" :class="{talk}">
<section v-if="home" class="hero"><Wave/><div><h1>{{greeting}}，{{name}}</h1><p>今天想从知识库里探索什么？</p></div></section>
<section v-if="talk" class="thread">
<h2>{{active?.title||'新建对话'}}</h2>
<div v-if="!active&&!pending" class="hint"><Sparkles/>{{ai?'输入问题开始对话':'选择文档，输入关键词，查找相关原文。'}}</div>
<article v-for="(m,i) in active?.messages" :key="i"><div class="bubble">{{m.question}}</div><strong><TextSearch/>{{m.scope}}</strong><div v-if="m.mode" class="markdown" v-html="md.render(m.answer)"></div><p v-else>{{m.answer}}</p>
<small role="alert" v-if="m.citation_warning" style="color:#c47717">{{m.citation_warning}}</small>
<div v-if="m.sources?.length" class="refs">
<small>{{m.mode==='rag'?'检索依据':'原文定位'}} · {{m.sources.length}} 个片段</small>
<button v-for="(s,j) in m.sources" :key="j" @click="locate(s)" :disabled="!docs.some(d=>d.id===s.doc&&d.name===s.name)">
<b>{{j+1}}</b><span class="min-w-0"><span class="block truncate">{{s.name}}</span>
<small>{{docs.some(d=>d.id===s.doc&&d.name===s.name)?(s.page?'第 '+s.page+' 页 · ':'')+'片段 '+s.part:'原文已删除'}} {{s.cosine!=null?' · 余弦 '+s.cosine+' · BM25 '+s.bm25:''}}</small></span><ArrowUpRight class="ml-auto"/></button>
</div>
<small v-if="m.usage">输入 {{m.usage.prompt_tokens}} · 输出 {{m.usage.completion_tokens}} · 本轮 {{m.usage.total_tokens}} Tokens</small></article>
<article v-if="pending"><div class="bubble">{{pending}}</div><strong><Sparkles/>{{mode==='demo'?'离线演示':'DeepSeek'}}</strong><div class="markdown" v-html="md.render(partial||'正在生成…')"></div></article>
<small v-if="tokens">本对话已记录 {{tokens}} Tokens</small><div ref="end"></div>
</section>
<section v-if="home||talk" class="compose">
<p v-if="failure" role="alert">{{failure}}</p>
<textarea :disabled="!!pending" ref="box" v-model="input" maxlength="4000" :placeholder="ai?'输入问题，按 Enter 发送…':'输入问题或关键词，检索知识库…'" @keydown.enter.exact="e=>{if(!e.isComposing){e.preventDefault();send()}}"></textarea>
<div class="flex items-center gap-3"><button v-if="docMode&&!pending" title="上传文档" @click="file?.click()"><Paperclip/></button>
<label v-if="docMode&&!pending" class="source"><BookOpen/><span class="truncate">{{docs.find(d=>d.id===scope)?.name||'全部知识库'}}</span><ChevronDown :size="14"/><select aria-label="选择文档" v-model="scope"><option :value="undefined">全部知识库</option><option v-for="d in docs" :key="d.id" :value="d.id">{{d.name}}</option></select></label>
<span class="grow"></span><select aria-label="对话模式" class="picker" v-model="mode" :disabled="busy" @change="failure=''">
<option value="local">本地检索</option><option value="rag">知识问答</option><option value="demo">离线演示</option><option value="deepseek">DeepSeek</option></select>
<button class="primary" v-if="pending" @click="controller?.abort()">停止</button><button v-else class="primary send" title="发送" :disabled="!input.trim()||busy||(paid&&!enabled)" @click="send"><span v-if="busy" class="animate-pulse">…</span><ArrowUp v-else :size="21"/></button></div>
<small v-if="mode==='rag'&&enabled" class="notice">将问题和所选范围内最多 3 段原文发送至 DeepSeek，可能产生费用。请勿发送敏感内容。</small>
<small v-else-if="paid" class="notice">{{enabled?'将发送当前问题及本对话最近 6 轮模型问答至 DeepSeek，可能产生费用。不会发送本地文档。':'此账号未配置密钥。请在项目根目录复制 .env.example 为 .env，填写用户名和密钥后刷新。'}}</small>
<small v-if="mode==='demo'" class="notice">仅演示预设回复的逐字显示与排版，不调用模型。</small>
</section>
<section v-if="home" class="cards grid grid-cols-3 gap-4">
<button v-for="s in shortcuts" :key="s.title" @click="s.action"><b><component :is="s.icon"/></b><div>{{s.title}}<small>{{s.desc}}</small></div><ArrowUpRight :size="16"/></button>
</section>
<Agents v-if="page==='智能体'" :api="api" :uid="account.id" :enabled="enabled" :docs="docs" @expired="reset" @locate="locate"/>
<Benchmark v-if="page==='评测中心'" :api="api"/>
<RetrievalLab v-if="page==='检索实验室'" :api="api" :docs="docs"/>
<section v-if="home||page==='知识库'||page==='对话记录'" class="list">
<div class="toolbar"><h2>{{home?'最近文档':page}}</h2><span class="grow"></span>
<button v-if="home" @click="go('知识库')">查看全部 <ArrowRight :size="15"/></button>
<button v-else-if="page==='知识库'" class="primary" @click="file?.click()"><Plus/>上传文档</button></div>
<input v-if="!home" class="field" placeholder="搜索名称…" v-model="filter">
<template v-if="page==='对话记录'">
<div v-for="c in chats.filter(c=>c.title.includes(filter))" :key="c.id" class="row"><button class="grow min-w-0" @click="openChat(c.id)"><History/><span class="truncate">{{c.title}}</span></button><small>{{new Date(c.time).toLocaleDateString()}}</small><button title="删除对话" @click="remove('chats',c.id)"><Trash2/></button></div>
<p v-if="!chats.some(c=>c.title.includes(filter))">暂无匹配的对话</p>
</template>
<template v-else>
<div v-for="d in docs.filter(d=>d.name.toLowerCase().includes(filter.toLowerCase())).slice(0,home?3:undefined)" :key="d.id" class="row">
<button class="grow min-w-0" @click="show(d)"><b :class="d.name.split('.').pop()?.toLowerCase()"><FileText/></b><span class="truncate">{{d.name}}</span></button>
<small>{{d.name.split('.').pop()?.toUpperCase()}}</small>
<button @click="openChat(undefined,d.id)"><MessageSquare :size="16"/>对话</button>
<button v-if="!home" title="删除文档" @click="remove('docs',d.id)"><Trash2/></button></div>
<p class="hint" v-if="!docs.some(d=>d.name.toLowerCase().includes(filter.toLowerCase()))"><FolderOpen/>暂无匹配的文档</p>
</template></section>
</div></main>
<dialog ref="dialog"><button class="float-right" title="关闭" @click="dialog?.close()"><X/></button>
<template v-if="preview"><h2>{{preview.name}}</h2><article><p>{{contextText[0]}}<mark v-if="contextText[1]" ref="highlight">{{contextText[1]}}</mark>{{contextText[2]}}</p></article><button class="primary" @click="openChat(undefined,preview.id);dialog?.close()">与文档对话</button></template>
<template v-else><h2>个人设置</h2><p>当前账号　{{account.username}}</p><p>DeepSeek · {{enabled?'已配置':'未配置，请在本机 .env 中设置 DEEPSEEK_USER 和 DEEPSEEK_API_KEY 后刷新'}}</p><p>显示名称</p><input class="field" maxlength="10" v-model="name"><button class="primary" @click="name=name.trim()||'艺文';localStorageSave(name);dialog?.close()">保存</button><button class="mt-6" @click="logout"><LogOut/>退出登录</button></template>
</dialog>
</template>
</div>
</template>
