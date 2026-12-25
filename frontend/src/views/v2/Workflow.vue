<template>
  <section class="stack flow" v-loading="busy && !planning" :element-loading-text="progress">
    <template v-if="flow">
      <div class="spread">
        <div class="line">
          <el-radio-group :model-value="tab" @change="switchTab">
            <el-radio-button value="read">S1　智能读标</el-radio-button>
            <el-radio-button value="plan" :disabled="!flow.read_at">S2　编制策划</el-radio-button>
            <el-radio-button v-for="n in [3,4,5,6]" :key="n" :value="String(n)" :disabled="!flow.planned_at || flow.lot.stage<n">S{{ n }}　{{ stages[n-1] }}</el-radio-button>
          </el-radio-group>
          <el-tag v-if="dirty" type="warning">尚未保存</el-tag>
          <el-tag v-else-if="tab==='plan'" :type="flow.planned_at?'success':'info'">{{ flow.planned_at?'已完成':planning?'策划中':'待完成' }}</el-tag>
          <el-tag v-else-if="tab==='read' && flow.read_at" type="success">已确认</el-tag>
          <el-tag v-else-if="!Number(tab)" type="info">待确认</el-tag>
        </div>
        <a v-if="user.can_export && flow.read_at && !dirty" class="download" :href="url+'/report'" download>下载读标报告及响应矩阵 .xlsx</a>
      </div>
      <Delivery v-if="Number(tab)" ref="delivery" :base="base" :screen="Number(tab)"
        :layouts="layouts" :facts="accepted.filter(r=>r.kind==='fact')" @sync="sync"
        @inspect="inspect" @navigate="n=>tab=String(n)" />
      <template v-else-if="tab==='read'">
        <section class="panel stack">
          <div class="spread">
            <h2>标段资料 · {{ flow.documents.length }}</h2>
            <div class="line" v-if="editable">
              <el-select style="width:138px" v-model="kind">
                <el-option v-for="(label,k) in kinds" :value="k" :label="label" :key="k" />
              </el-select>
              <input hidden ref="uploader" type="file" accept=".txt,.pdf,.docx" @change="upload" />
              <el-button type="primary" :disabled="dirty" @click="uploader.click()">上传并解析</el-button>
            </div>
          </div>
          <p>支持 DOCX、文字版 PDF 和 TXT，每份最多 25 MB。上传时在本地提取，扫描件需先做 OCR。补遗请单独上传。</p>
          <div class="hr stack" v-for="d in flow.documents" :key="d.id">
            <div class="spread">
              <div class="line"><span class="pill">{{ kinds[d.kind] }}</span><b>{{ d.filename }}</b><span class="muted">{{ d.count }} 条原文</span></div>
              <div class="line">
                <el-button link type="primary" @click="inspect(d.id)">查阅原文</el-button>
                <a class="download" v-if="user.can_export" :href="url+'/sources/'+d.id+'/file'" download>原件</a>
                <el-button v-if="editable && user.can_ai && d.batches" link type="primary" :disabled="dirty" @click="improve(d)">DeepSeek 补充提取</el-button>
                <el-button v-if="editable" link type="danger" :disabled="dirty" @click="removeDoc(d)">移除</el-button>
              </div>
            </div>
            <p v-if="d.warnings.length" class="warning">{{ d.warnings.slice(0,6).join('，') }}（共 {{ d.warnings.length }} 页，请核对原件）</p>
            <div class="line" v-if="d.lots.length || editable">
              <span class="muted" v-if="d.lots.length">识别的标段</span>
              <el-tag v-for="name in d.lots" :key="name">{{ name }}</el-tag>
              <el-button link v-if="editable" type="primary" :disabled="dirty" @click="assign(d)">将此文件用于其他标段</el-button>
            </div>
          </div>
        </section>
        <section class="panel stack" v-if="flow.documents.length">
          <div class="spread">
            <h2>读标报告与事实核对</h2>
            <span class="muted">已采纳 {{ accepted.length }} 条　评分项满分合计 {{ total }} 分</span>
          </div>
          <div class="hint">逐条核对原文与适用标段。取消勾选可保留被补遗替代的记录。点击「查阅原文」可从任意行补录。{{ dirty?' 请保存后再上传文件或切换标段。':'' }}</div>
          <div v-if="conflicts.size" class="warning spread">
            <span>同名事实存在不同值，请取消采纳无效记录或细分名称：{{ [...conflicts.keys()].join('、') }}</span>
            <el-button link type="primary" @click="showConflicts">{{ reviewing?'重新列出未处理项':'查看冲突' }}</el-button>
          </div>
          <div class="spread" ref="readingFilters">
            <div class="line">
              <el-radio-group v-model="filter" size="small">
                <el-radio-button value="">全部</el-radio-button>
                <el-radio-button v-for="k in ['fact','score','requirement','conflict','heading']" :key="k" :value="k">
                  {{ k==='conflict' ? '事实冲突 '+conflicts.size+' 组' : labels[k]+' '+items.filter(r=>r.kind===k).length }}
                </el-radio-button>
              </el-radio-group>
              <el-input v-model="keyword" clearable style="width:170px" placeholder="搜索名称、内容" />
            </div>
            <el-button v-if="editable" plain @click="inspect(flow.documents[0].id)">从原文补录</el-button>
          </div>
          <div v-if="filtered.length" class="grid-scroll">
            <div class="read-row muted"><span>采纳</span><span>类型</span><span>条目名称</span><span>内容 / 评分依据</span><span>满分</span><span>原文出处</span></div>
            <template v-for="group in pageGroups" :key="group.name">
              <div v-if="reviewing" class="conflict-title line">
                <b>{{ group.name }}</b>
                <el-tag v-if="group.rows.some(inConflict)" type="warning" size="small">待处理</el-tag>
                <el-tag v-else type="success" size="small">已处理</el-tag>
              </div>
              <div v-for="r in group.rows" :key="r.id" class="read-row" :class="{off:!r.accepted}">
                <el-checkbox v-model="r.accepted" :disabled="!editable" aria-label="采纳" />
                <el-select v-model="r.kind" :disabled="!editable" @change="r.points=null">
                  <el-option v-for="(label,k) in labels" :key="k" :value="k" :label="label" />
                </el-select>
                <el-input type="textarea" autosize v-model="r.title" maxlength="240" :readonly="!editable" placeholder="填写名称" />
                <el-input type="textarea" :autosize="{minRows:1,maxRows:5}" v-model="r.value" maxlength="3000" :readonly="!editable" placeholder="填写具体内容" />
                <el-input-number v-if="r.kind==='score'" style="width:75px" v-model="r.points" :min="0" :max="1000" :controls="false" :disabled="!editable" />
                <span v-else>—</span>
                <div>
                  <button class="source-link" @click="inspect(r.source,r.line)">{{ fileLabel(r) }}</button>
                  <small>{{ r.origin }} · {{ kinds[sources[r.source]?.kind] }}</small>
                </div>
              </div>
            </template>
          </div>
          <p v-else-if="reviewing">{{ conflicts.size?'未找到匹配的冲突，请调整搜索词。':'已采纳的工程事实中没有同名不同值的记录。' }}</p>
          <p v-else>暂无匹配条目。可从原文补录，或使用 DeepSeek 补充提取。</p>
          <el-pagination v-if="filtered.length>pageSize" v-model:current-page="page" :page-size="pageSize" :total="filtered.length" layout="prev,pager,next" />
          <div class="spread hr">
            <p>{{ flow.read_at?'修改读标并重新确认后，将自动更新策划。':'确认后自动编制目录和响应矩阵，并进入资料核验。' }}</p>
            <div class="line">
              <el-button v-if="editable" :disabled="!dirty" @click="saveReading(false)">保存核对草稿</el-button>
              <el-button v-if="editable && (dirty || !flow.read_at)" type="primary" @click="saveReading(true)">确认读标并自动策划</el-button>
              <el-button v-else-if="flow.read_at" type="primary" @click="switchTab('plan')">查看编制策划 →</el-button>
            </div>
          </div>
        </section>
      </template>
      <template v-else>
        <section class="panel stack">
          <div class="spread">
            <h2>编制策划 · {{ flow.planned_at?'已完成':planning?'自动处理中':'待完成' }}</h2>
            <el-button v-if="flow.planned_at" type="primary" @click="switchTab('3')">进入资料核验 →</el-button>
            <el-button v-else-if="editable && !planning" type="primary" @click="run(autoPlan)">继续自动策划</el-button>
          </div>
          <template v-if="planning">
            <div class="hint" role="status">{{ progress }}</div>
            <el-progress :percentage="Math.floor(processed*100/Math.max(1,targets.length))" />
          </template>
          <p v-else-if="!flow.planned_at">{{ editable?'已保存的批次会保留，继续时从上次进度开始。':'当前标段尚未完成自动策划。' }}</p>
          <template v-else>
            <div v-if="plan.automation" class="hint">
              自动策划已保存。AI 分配 {{ plan.automation.ai }} 条，本地匹配 {{ plan.automation.local }} 条，全文核验 {{ globalCount }} 条，目录索引 {{ indexCount }} 条。
              <span v-if="plan.automation.failed_batches">部分批次 AI 未能完成，已使用本地规则处理。</span>
            </div>
            <p v-if="plan.note">{{ plan.note }}</p>
            <details v-if="flow.differences.length" class="warning">
              <summary>查看目录差异</summary>
              <div v-for="n in flow.differences" :key="n">{{ n }}</div>
            </details>
            <h3>编制目录 · {{ plan.chapters.length }} 章</h3>
            <div v-for="(c,i) in plan.chapters" :key="c.id" class="line" :style="{paddingLeft:(c.level-1)*16+'px'}">
              <span class="muted">{{ i+1 }}</span><b>{{ c.title }}</b><span class="pill">{{ c.origin }}</span>
            </div>
          </template>
        </section>
        <section class="panel stack" v-if="flow.planned_at">
          <div class="spread">
            <h2>评分响应矩阵 · {{ targets.length }} 条</h2>
            <el-checkbox v-if="globalCount" v-model="onlyGlobal">仅看全文核验项</el-checkbox>
          </div>
          <p v-if="globalCount">未定位到具体章节的条目将在响应审查时检索全文。目录索引仅保留原文出处。</p>
          <p v-if="!targets.length">本标段没有已采纳的评分项或招标要求。</p>
          <div class="matrix-row hr" v-for="r in matrixRows.slice((matrixPage-1)*matrixSize,matrixPage*matrixSize)" :key="r.id">
            <div><span class="pill">{{ r.kind==='score'?r.points+' 分':'招标要求' }}</span>　<b>{{ r.title }}</b>
              <p v-if="r.value!==r.title">{{ r.value }}</p>
              <button class="source-link" @click="inspect(r.source,r.line)">{{ fileLabel(r) }}</button>
            </div>
            <div class="line">
              <span v-if="scopes[r.id]" class="muted">{{ scopes[r.id] }}</span>
              <span v-for="id in plan.mapping[r.id]" :key="id" class="pill">{{ chapterLabels[id] }}</span>
            </div>
          </div>
          <el-pagination v-if="matrixRows.length>matrixSize" v-model:current-page="matrixPage" :page-size="matrixSize" :total="matrixRows.length" layout="prev,pager,next" />
        </section>
      </template>
    </template>
    <el-drawer v-model="drawer" :title="original?.filename" size="min(640px,88vw)">
      <div v-if="original" class="stack">
        <el-input v-model="search" clearable placeholder="搜索原文" />
        <el-pagination small layout="prev,pager,next" v-model:current-page="sourcePage" :total="matches.length" :page-size="15" />
        <div v-for="s in matches.slice((sourcePage-1)*15,sourcePage*15)" :key="s.i" :id="'line-'+s.i" class="excerpt" :class="{highlight:s.i===focus}">
          <div class="spread">
            <span class="muted">{{ s.loc }} · #{{ s.i+1 }}</span>
            <el-button v-if="editable && tab==='read'" link type="primary" @click="addItem(s)">补录此条</el-button>
          </div>
          <div>{{ s.text }}</div>
        </div>
      </div>
    </el-drawer>
  </section>
</template>
<script setup>
import { computed, onMounted, onUnmounted, ref, watch, nextTick } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { user, editable } from '../../session'
import { api } from '../../api'
import Delivery from './Delivery.vue'
import { read, send, useAction, confirmAction, stages } from './shared'

const props=defineProps({path:String, initial:String,layouts:Array})
const delivery=ref(null)
function sync(revision,stage){
  flow.value.revision=revision
  flow.value.lot.stage=stage
  emit('progress',stage)
}
const emit=defineEmits(['progress','assigned'])
const base=props.path
const url='/api/v2/'+base
const {busy,run}=useAction()
const flow=ref(null), items=ref([])
const tab=ref('read'), progress=ref('加载中…'), snapshot=ref('')
const uploader=ref(null), kind=ref('tender'), filter=ref(''), keyword=ref(''), page=ref(1)
const kinds={tender:'招标文件',addendum:'补遗文件',support:'补充资料'}
const labels={fact:'工程事实',score:'评分项',requirement:'招标要求',heading:'指定目录'}
const sources=computed(()=>Object.fromEntries(flow.value.documents.map(d=>[d.id,d])))
const accepted=computed(()=>items.value.filter(r=>r.accepted))
const targets=computed(()=>accepted.value.filter(r=>['score','requirement'].includes(r.kind)))
const total=computed(()=>Number(targets.value.reduce((n,r)=>n+(r.kind==='score'?r.points||0:0),0).toFixed(2)))
const plan=computed(()=>flow.value?.plan || {})
const scopes=computed(()=>plan.value.automation?.scopes || {})
const globalCount=computed(()=>Object.values(scopes.value).filter(s=>s==='全文核验').length)
const indexCount=computed(()=>Object.values(scopes.value).filter(s=>s==='目录索引').length)
const chapterLabels=computed(()=>Object.fromEntries(plan.value.chapters.map((c,i)=>[c.id,(i+1)+' · '+c.title])))
const matrixRows=computed(()=>onlyGlobal.value?targets.value.filter(r=>scopes.value[r.id]==='全文核验'):targets.value)
const matrixPage=ref(1), matrixSize=20, onlyGlobal=ref(false)
const planning=ref(false), processed=ref(0)
watch(onlyGlobal,()=>{matrixPage.value=1})
const dirty=computed(()=>!!flow.value && JSON.stringify(items.value)!==snapshot.value)
const conflicts=computed(()=>{
  const groups=new Map()
  for(const r of accepted.value){
    if(r.kind!=='fact') continue
    const name=r.title.trim()
    if(!groups.has(name)) groups.set(name,[])
    groups.get(name).push(r)
  }
  for(const [name,rows] of groups){
    if(!rows.some(r=>r.value.trim()!==rows[0].value.trim())) groups.delete(name)
  }
  return groups
})
const readingFilters=ref(null), reviewing=computed(()=>filter.value==='conflict')
const reviewGroups=ref([])
const inConflict=r=>r.accepted && r.kind==='fact' && conflicts.value.has(r.title.trim())
// 进入审查时固定分组，行仍引用原条目，避免修改名称或取消采纳时输入框消失。
function collectConflicts(){
  reviewGroups.value=Array.from(conflicts.value,([name,rows])=>({name,rows}))
  keyword.value=''
  page.value=1
}
watch([reviewing,items],()=>{
  if(reviewing.value) collectConflicts()
  else reviewGroups.value=[]
})
function showConflicts(){
  if(reviewing.value) collectConflicts()
  else filter.value='conflict'
  nextTick(()=>readingFilters.value?.scrollIntoView({block:'start'}))
}
// 仅在改变搜索词或重新分组时筛选，编辑命中内容时保持整组可见。
const matchedGroups=ref([])
watch([reviewGroups,keyword],([groups,term])=>{
  matchedGroups.value=groups.filter(g=>g.rows.some(r=>(r.title+r.value).includes(term.trim())))
})
const pageSize=computed(()=>reviewing.value?6:12)
const filtered=computed(()=>{
  if(reviewing.value) return matchedGroups.value
  const term=keyword.value.trim()
  return items.value.filter(r=>(!filter.value || r.kind===filter.value) && (r.title+r.value).includes(term))
})
const pageGroups=computed(()=>{
  const rows=filtered.value.slice((page.value-1)*pageSize.value,page.value*pageSize.value)
  return reviewing.value?rows:[{name:'',rows}]
})
watch([filter,keyword],()=>{page.value=1})
const fileLabel=r=>(sources.value[r.source]?.filename||'')+' · #'+(r.line+1)
async function load(prefer,advance=true){
  const data=await read(base+'/workflow')
  flow.value=data
  items.value=data.items
  matrixPage.value=1
  onlyGlobal.value=false
  tab.value=data.planned_at && prefer!=='read' && prefer!=='plan' ? String(data.lot.stage)
    :data.read_at && prefer!=='read'?'plan':'read'
  snapshot.value=JSON.stringify(items.value)
  emit('progress',data.lot.stage,data.revision>0)
  if(advance && tab.value==='plan' && !data.planned_at) await autoPlan()
}
onMounted(()=>{
  window.addEventListener('beforeunload',warn)
  run(()=>load(props.initial))
})
function warn(e){ if(dirty.value || busy.value){ e.preventDefault(); e.returnValue='' } }
onUnmounted(()=>window.removeEventListener('beforeunload',warn))
async function canLeave(){
  if(delivery.value && !await delivery.value.canLeave())return false
  if(busy.value){ElMessage.warning('正在处理，请稍候');return false}
  return !dirty.value || await confirmAction('未保存的读标核对修改将丢失。','确定离开？')
}
defineExpose({canLeave})
async function switchTab(next){
  if(next===tab.value || !await canLeave())return
  if(dirty.value) run(()=>load(next))
  else {
    tab.value=next
    if(next==='plan' && !flow.value.planned_at) run(autoPlan)
  }
}
async function allowReset(){
  return !flow.value.read_at || await confirmAction('重新确认读标后将自动更新目录和响应矩阵。','重新核对资料？')
}
async function upload(e){
  const file=e.target.files[0]
  e.target.value=''
  if(!file || !await allowReset())return
  const data=new FormData()
  data.append('file',file)
  data.append('kind',kind.value)
  data.append('revision',flow.value.revision)
  run(async()=>{
    progress.value='正在解析原文…'
    const result=await send(base+'/sources',data)
    await load('read')
    filter.value=keyword.value=''
    page.value=1
    ElMessage.success('已提取 '+result.added+' 条候选内容，请核对原文')
  })
}
async function removeDoc(d){
  if(!await confirmAction('移除原件及来自该文件的全部条目，读标与策划需重新确认。','移除「'+d.filename+'」？'))return
  run(async()=>{
    await send(base+'/sources/'+d.id+'?revision='+flow.value.revision,null,'delete')
    await load('read')
  })
}
async function assign(d){
  const result=await ElMessageBox.prompt('输入目标标段名称。将复制完整原件并按该标段重新提取，不复制人工核对结果。不存在的标段会自动创建。','将共用文件分配至本项目其他标段',{
    inputValue:d.lots.find(n=>n!==flow.value.lot.name)||'',inputPattern:/^.{1,120}$/,confirmButtonText:'复制并进入',cancelButtonText:'取消'
  }).catch(()=>null)
  if(result)run(async()=>{
    const res=await send(base+'/sources/'+d.id+'/assign',{revision:flow.value.revision,name:result.value})
    emit('assigned',res.id)
  })
}
const longPost=async (path,revision)=>(await api.post('/v2/'+base+path,{revision},{timeout:850000})).data
async function improve(d){
  if(!await confirmAction('将向已配置的 DeepSeek 发送此文件的适用文本和标段名，分 '+d.batches+' 次处理。新增候选项后需重新确认读标。','补充提取？'))return
  run(async()=>{
    let revision=flow.value.revision, added=0, rejected=0
    try{
      for(let i=0;i<d.batches;i++){
        progress.value='DeepSeek 正在提取 '+(i+1)+' / '+d.batches
        const res=await longPost('/sources/'+d.id+'/extract?batch='+i,revision)
        revision=res.revision
        added+=res.added
        rejected+=res.rejected
      }
      ElMessage.success('新增 '+added+' 条，过滤无效引用 '+rejected+' 条')
    }finally{
      progress.value='正在同步…'
      await load('read')
    }
  })
}
const original=ref(null), drawer=ref(false), focus=ref(-1), search=ref(''), sourcePage=ref(1)
const matches=computed(()=>original.value.segments.map((s,i)=>({...s,i})).filter(s=>s.text.includes(search.value.trim())))
watch(search,()=>{sourcePage.value=1})
function inspect(id,line=-1){
  run(async()=>{
    original.value={...await read(base+'/sources/'+id),id}
    focus.value=line
    search.value=''
    await nextTick()
    sourcePage.value=Math.floor(Math.max(line,0)/15)+1
    drawer.value=true
    await nextTick()
    setTimeout(()=>document.getElementById('line-'+Math.max(0,line))?.scrollIntoView({block:'center'}),300)
  })
}
async function addItem(s){
  if(reviewing.value) filter.value='fact'
  const row={id:crypto.randomUUID(),kind:filter.value||'fact',title:s.text.slice(0,30),value:s.text,points:null,
    accepted:true,source:original.value.id,line:s.i,origin:'人工'}
  items.value.unshift(row)
  keyword.value=''
  page.value=1
  drawer.value=false
  ElMessage.success('已补录到列表第一行，请核对类型、名称和内容')
}
async function saveReading(confirm){
  if(confirm && accepted.value.some(r=>r.kind==='score' && r.points==null))return ElMessage.warning('请填写已采纳评分项的满分')
  if(confirm && conflicts.value.size){
    showConflicts()
    return ElMessage.warning('请先处理同名事实冲突')
  }
  if(confirm && !await confirmAction('采纳 '+accepted.value.length+' 条，其中评分项 '+targets.value.filter(r=>r.kind==='score').length+' 条。请确认归属标段、原文、分值及补遗均已核对。'+(user.value.can_ai?'确认后会将标段名、目录、评分项和招标要求分批发送给 DeepSeek，自动保存策划。':'确认后按本地规则自动完成策划。'),'确认读标并自动策划？'))return
  if(!confirm && !await allowReset())return
  run(async()=>{
    await send(base+'/reading',{revision:flow.value.revision,items:items.value,confirm},'put')
    await load(confirm?'plan':'read')
    if(!confirm) ElMessage.success('核对草稿已保存')
  })
}
async function autoPlan(){
  if(!editable.value || !flow.value.read_at || flow.value.planned_at || planning.value) return
  planning.value=true
  processed.value=plan.value.automation?.revision===flow.value.revision ? Object.keys(plan.value.mapping).length : 0
  try{
    let revision=flow.value.revision
    while(true){
      progress.value='正在生成目录并分配响应章节，已处理 '+processed.value+' / '+targets.value.length+' 条。每批完成后自动保存。'
      const result=await longPost('/auto-plan',revision)
      revision=result.revision
      processed.value=result.processed??targets.value.length
      if(result.complete) break
    }
    progress.value='策划已保存，正在进入资料核验…'
    await load('3')
    ElMessage.success('自动策划已完成，可在「编制策划」查看目录与响应矩阵')
  }catch(err){
    if(err.response?.status===409){
      await load('plan',false)
      if(flow.value.planned_at){ tab.value='3'; return }
    }
    if(err.response?.status===404 && err.response.data?.detail==='Not Found'){
      ElMessage.error('当前后端未加载自动策划接口，请检查后端版本和端口')
      return
    }
    throw err
  }finally{
    planning.value=false
    progress.value='正在同步…'
  }
}
</script>
<style scoped>
.flow { min-width:0 }
.warning { color:#a3550a; background:#fff6e7; padding:9px 12px; border-radius:6px }
.source-link,.download { color:var(--brand); font-size:13px; text-decoration:none; cursor:pointer; background:none; border:0; padding:0; text-align:left; overflow-wrap:anywhere }
.matrix-row .source-link { display:block; margin-top:4px }
.source-link:hover,.download:hover { text-decoration:underline }
.read-row { min-width:840px; display:grid; align-items:center; gap:10px; grid-template-columns:36px 118px 1fr 1.6fr 75px 150px; padding:10px 0; border-bottom:1px solid var(--line) }
.read-row small { display:block; color:var(--text-2) }
.grid-scroll { overflow:auto }
.read-row.off { background:#f2f4f7; color:#67768a }
.conflict-title { min-width:840px; background:var(--paper); padding:8px 12px }
.matrix-row { display:grid; grid-template-columns:1fr 1fr; gap:20px; align-items:center }

.excerpt { padding:12px; line-height:1.8; border-bottom:1px solid var(--line); white-space:pre-wrap; overflow-wrap:anywhere }
.highlight { background:#fff2ca; color:#684000 }
</style>
