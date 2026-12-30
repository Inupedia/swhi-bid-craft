<template>
  <section v-if="d" class="stack production" v-loading="busy && !batchWriting">
    <section class="panel stack" v-if="screen<=4 && editable">
      <div class="spread">
        <h2>{{ screen===3?'资料核验':'分章编写' }} · {{ d.chapters.length }} 章</h2>
        <el-button type="primary" :disabled="busy || !!candidate || streaming" @click="advanceStage">
          {{ nextLabel }}
        </el-button>
      </div>
      <p v-if="screen===3">已按标段匹配原文和响应项，可直接确认，也可逐章调整。
        {{ user.can_ai?'确认后将分章发送本标段事实、依据、要求和模板给 DeepSeek，自动编写思路与正文。':'当前账号未开通 AI，将按已核验资料整理待完善的章节提纲。' }}
      </p>
      <p v-else>已准备 {{ readyCount }} / {{ d.chapters.length }} 章。已有内容会保留，确认后保存版本并自动检查全文。可在下方按章修改。</p>
      <details v-if="d.whole_document?.length">
        <summary>全文核验 · {{ d.whole_document.length }} 条</summary>
        <div v-for="r in d.whole_document" :key="r.id" class="hr">{{ r.title }}
          <el-button link type="primary" @click="emit('inspect',r.source,r.line)">查看原文</el-button>
        </div>
      </details>
    </section>
    <el-dialog :model-value="batchWriting" title="自动编写" append-to-body width="min(820px,90vw)"
      :show-close="false" :close-on-click-modal="false" :close-on-press-escape="false">
      <div role="status">{{ batchMessage }}</div>
      <el-progress :percentage="Math.floor(readyCount*100/d.chapters.length)" />
      <div class="editor-box" v-if="candidate?.action==='write'">
        <TiptapEditor :model-value="candidate.html" generating />
      </div>
      <p v-else class="keep">{{ candidate?.text }}</p>
      <template #footer>
        <el-button :disabled="paused" @click="paused=true">本章完成后暂停</el-button>
      </template>
    </el-dialog>
    <section class="panel stack" v-if="editable && user.can_ai && (screen===3 || screen===5 || (screen===6 && user.can_export))">
      <div class="spread">
        <div>
          <b>{{ assistLabel }}</b>
          <p>按后台已发布技能分析已保存内容。未命中时不会调用模型。</p>
        </div>
        <div class="line">
          <el-select v-if="screen===5" v-model="cid" style="width:230px" aria-label="技能审查章节">
            <el-option v-for="c in d.chapters" :key="c.id" :label="c.title" :value="c.id"/>
          </el-select>
          <el-button type="primary" plain :disabled="!!dirty" @click="advise">运行技能</el-button>
        </div>
      </div>
      <div v-if="advice" class="hint">
        <b>{{ advice.matches.filter(m=>m.applied).map(m=>m.name+' V'+m.version).join('、') }}</b>
        <div class="keep">{{ advice.text }}</div>
        <el-button v-if="screen===3" link type="primary" @click="adoptBasis">加入核验说明</el-button>
        <el-button v-if="screen===5" link type="primary" @click="sendBack(cid,advice.text.slice(0,4000))">用建议起草退回意见</el-button>
      </div>
    </section>
    <div v-if="screen<=4" class="split">
      <aside class="panel stack">
        <h3>{{ screen===3?'资料核验':'章节编写' }} · {{ count }}/{{ d.chapters.length }}</h3>
        <div class="chapters">
          <button v-for="c in d.chapters" :key="c.id" :title="c.title" class="side-link"
            :style="{paddingLeft:(c.level-1)*9+8+'px'}" :class="{selected:c.id===cid}" @click="choose(c.id)">
            {{ done(c.id)?'✓':d.sections[c.id].feedback?'!':'○' }}　{{ c.title }}
          </button>
        </div>
        <div class="hr">
          <b>已确认事实</b>
          <p v-for="f in facts" :key="f.id">{{ f.title }}　{{ f.value }}</p>
        </div>
        <el-button v-if="screen===3 && d.stage>=4" type="primary" @click="go(4)">进入分章编写 →</el-button>
        <el-button v-if="screen===4 && d.stage>=5" type="primary" @click="go(5)">进入响应审查 →</el-button>
      </aside>
      <div class="stack">
        <section class="panel stack">
          <div class="spread">
            <h2>{{ chapter.title }}</h2>
            <el-tag v-if="dirty" type="warning">未保存</el-tag>
            <el-tag v-else :type="done(cid)?'success':'info'">{{ done(cid)?'已确认':'待确认' }}</el-tag>
          </div>
          <div v-if="s.feedback" class="notice">退回意见　{{ s.feedback }}</div>
          <div v-if="chapter.targets.length" class="stack">
            <div v-for="r in chapter.targets" :key="r.id">
              <span class="pill">{{ r.kind==='score'?r.points+' 分':'招标要求' }}</span>　{{ r.title }}
              <el-button type="primary" link @click="emit('inspect',r.source,r.line)">查看原文</el-button>
              <p v-if="r.title!==r.value">{{ r.value }}</p>
            </div>
          </div>
          <p v-else>本章未分配评分项或强制要求。</p>
          <div v-if="chapter.blocks.length" class="hr">
            <b>模板内容</b>
            <p class="keep" v-for="(block,i) in chapter.blocks" :key="i">{{ modes[block.mode] }}　{{ block.text }}</p>
          </div>
        </section>
        <section class="panel stack" v-if="screen===3">
          <h3>检索资料与选择依据</h3>
          <div class="line">
            <el-select style="width:155px" v-model="group" @change="lookup">
              <el-option v-for="g in groups" :key="g" :label="g" :value="g" />
            </el-select>
            <el-input class="grow" v-model="q" clearable placeholder="输入关键词按相似度检索，留空查看前 60 条" @keyup.enter="lookup" />
            <el-button @click="lookup" type="primary" plain>检索</el-button>
          </div>
          <div v-if="results" class="results">
            <p v-if="!results.length">暂无匹配记录，请换关键词或资料类型。</p>
            <div v-for="r in results" class="hr" :key="r.id">
              <div class="spread"><b>{{ r.title }}</b>
                <el-button link v-if="editable" type="primary" :disabled="s.refs.some(v=>v.id===r.id)" @click="s.refs.push(r)">选用</el-button>
              </div>
              <p class="keep">{{ r.text }}</p>
            </div>
          </div>
          <h3>本章依据 · {{ s.refs.length }}</h3>
          <div v-for="(r,i) in s.refs" :key="r.id" class="hr">
            <div class="spread">
              <div><span class="pill">{{ r.group }}</span>　{{ r.title }}</div>
              <el-button v-if="editable" link type="danger" @click="s.refs.splice(i,1)">移除</el-button>
            </div>
            <p class="keep">{{ r.text }}</p>
          </div>
          <el-input type="textarea" :rows="3" maxlength="3000" :readonly="!editable" v-model="s.basis" placeholder="核验说明，例如依据招标文件第 3 章及第 1 号补遗。未选资料时必填。" />
          <div class="spread">
            <h3>缺件与待办 · {{ s.todos.filter(t=>!t.done).length }} 项未完成</h3>
            <el-button link v-if="editable" type="primary" @click="s.todos.push({text:'',done:false})">＋ 登记缺件</el-button>
          </div>
          <div class="line" v-for="(t,i) in s.todos" :key="i">
            <el-checkbox v-model="t.done" :disabled="!editable">已补齐</el-checkbox>
            <el-input v-model="t.text" maxlength="240" class="grow" :readonly="!editable" placeholder="缺件或待办内容" />
            <el-button link type="danger" v-if="editable" @click="s.todos.splice(i,1)">删除</el-button>
          </div>
          <p>未补齐的资料会列入审查清单，只能导出待完善内部稿。重新核验后会保留已有正文。</p>
          <div class="line" v-if="editable">
            <el-button :disabled="!dirty" @click="verify(false)">保存核验草稿</el-button>
            <el-button type="primary" :disabled="s.verified&&!dirty" @click="verify(true)">确认本章依据</el-button>
          </div>
        </section>
        <template v-else>
          <section class="panel stack">
            <div class="spread"><h3>编写思路</h3>
              <el-button v-if="editable && user.can_ai" @click="generate('outline')" :disabled="!!streaming">AI 生成思路</el-button>
            </div>
            <details><summary>核验依据与缺件 · {{ s.refs.length }} 条引用</summary>
              <p>{{ s.basis }}</p>
              <p v-for="r in s.refs" :key="r.id">{{ r.title }}　{{ r.text }}</p>
              <p v-for="t in s.todos" :key="t.text">{{ t.done?'已补齐':'待补' }}　{{ t.text }}</p>
            </details>
            <el-input v-model="s.outline" type="textarea" :autosize="{minRows:3,maxRows:12}" maxlength="12000"
              :readonly="!editable || !!streaming || bodyChanged" placeholder="编写本章思路，或使用 AI 生成候选思路" />
            <p v-if="bodyChanged">正文或经验有未保存的修改。保存草稿后可再调整思路。</p>
            <div class="line" v-if="editable">
              <el-button @click="saveOutline(false)" :disabled="!outlineChanged || !!streaming">保存思路</el-button>
              <el-button type="primary" :disabled="(s.outlined&&!outlineChanged) || !s.outline.trim() || !!streaming" @click="saveOutline(true)">确认编写思路</el-button>
            </div>
          </section>
          <section v-if="s.outlined && !outlineChanged" class="panel stack">
            <div class="spread">
              <h3>章节正文 {{ s.number?'· 最近版本 V'+s.number:'' }}</h3>
              <el-button v-if="user.can_ai && editable" @click="generate('write')" :disabled="!!streaming">AI 生成正文</el-button>
            </div>
            <div v-if="chapter.fixed" class="hint">
              固定段与变量段由系统排在正文前，编辑器中无需重写。
              <div v-html="chapter.fixed" class="rich" />
            </div>
            <label v-for="v in chapter.variables" :key="v" class="line">
              {{ v }}<el-input class="grow" v-model="s.fills[v]" :readonly="!editable" maxlength="1000" placeholder="补齐本章模板变量，保存后更新预览" />
            </label>
            <div class="editor-box">
              <TiptapEditor :key="editorKey" v-model="s.body" live :generating="!!streaming || !!candidate"
                :image-upload="uploadImage" :filter-pasted-html="chapterHtml" @save="saveDraft(false)" />
              <p v-if="uploading">正在插入图片，请稍候…</p>
            </div>
            <div v-if="editable && user.can_ai" class="line">
              <el-input class="grow" v-model="instruction" maxlength="3000" placeholder="修改要求，例如补充本章施工时序" />
              <el-button :disabled="!!streaming||!instruction.trim()||dirty" @click="generate('revise')">按要求改稿</el-button>
            </div>
            <el-checkbox v-if="chapter.blocks.some(b=>b.mode==='manual')" v-model="s.manual_checked" :disabled="!editable">已在正文中完成模板要求的人工填写项</el-checkbox>
            <div class="spread"><b>编写经验（仅本标段复用）</b>
              <el-button v-if="editable && user.can_ai" link type="primary" :disabled="!!streaming||dirty" @click="generate('lesson')">从已保存正文提炼经验</el-button>
            </div>
            <el-input v-model="s.lesson" maxlength="2000" type="textarea" placeholder="可选，确认版本时保存" :readonly="!editable"/>
            <div class="spread" v-if="editable">
              <p>改稿或提炼前请先保存正文。确认版本后可从下方历史恢复。</p>
              <div class="line">
              <el-button @click="saveDraft(false)" :disabled="busy || !!streaming || !dirty">保存草稿</el-button>
              <el-button type="primary" @click="saveDraft(true)" :disabled="busy || !!streaming || (s.confirmed&&!dirty)">确认并保存版本</el-button>
              </div>
            </div>
          </section>
          <section v-if="candidate && !batchWriting" class="panel stack proposal">
            <div class="spread"><h3>AI 候选 · {{ actions[candidate.action] }}</h3>
              <el-button v-if="streaming" @click="stop">停止生成</el-button>
            </div>
            <div v-if="['write','revise'].includes(candidate.action)" class="editor-box">
              <p v-if="streaming && candidate.action==='revise' && s.body.includes('<img')">正在改稿，保留原图、图号和图题…</p>
              <TiptapEditor :model-value="candidate.html" generating />
            </div>
            <div v-else class="keep">{{ candidate.text }}</div>
            <div v-if="!streaming" class="line">
              <el-button @click="candidate=null">放弃</el-button>
              <el-button type="primary" :disabled="!candidate.complete" @click="accept">采纳到编辑区</el-button>
            </div>
          </section>
          <section class="panel stack">
            <h3>版本记录</h3>
            <p v-if="!versions.length">确认本章正文后生成版本记录。</p>
            <div v-for="v in versions" :key="v.id" class="spread hr">
              <span>V{{ v.number }}　{{ stamp(v.created_at) }}　{{ v.title }}</span>
              <el-button link type="primary" @click="showVersion(v)">比对与恢复</el-button>
            </div>
          </section>
        </template>
      </div>
    </div>
    <template v-else-if="screen===5">
      <section class="panel stack">
        <div class="spread"><h2>响应审查</h2>
          <div v-if="editable" class="line">
            <el-button v-if="!d.approved_at && !pending" @click="review('check')">{{ d.review.issues?'重新检查':'开始检查' }}</el-button>
            <el-button v-if="d.approved_at || pending" type="primary" @click="go(6)">进入初稿导出 →</el-button>
            <el-button v-else-if="d.review.issues" type="primary" :disabled="cover!==d.cover" @click="review(hard?'pending':'approve')">
              {{ hard?'确认保留问题，进入内部稿导出':'确认审查通过并进入导出' }}
            </el-button>
          </div>
        </div>
        <p>核对评分与要求关键词、工期及部分工程参数、旧值、待办和占位符。语义完整性及实际承诺仍需人工核实。</p>
        <details v-if="d.front.length || d.cover" :open="d.front_pending">
          <summary>封面补充内容 {{ d.front_pending?'· 需补齐':'' }}</summary>
          <p>默认使用模板首个章节前的文字。可在下方填写完整替代内容。</p>
          <p class="keep" v-for="(b,i) in d.front" :key="i">{{ b.text }}</p>
          <el-input v-model="cover" type="textarea" :readonly="!editable" placeholder="封面补充内容，留空使用模板原文" />
          <el-button v-if="editable" :disabled="cover===d.cover" @click="change('/cover',{text:cover})">保存封面并待复查</el-button>
        </details>
        <div v-if="d.review.issues" :class="hard?'notice':'hint'">
          检查发现 {{ hard }} 项必改问题、{{ d.review.issues.length-hard }} 项提示。
          {{ hard?'当前版本审查未通过，可保留问题清单导出待完善内部稿。':'可直接确认，也可先修改章节并重新检查。' }}
        </div>
        <el-input v-if="editable && d.review.issues && !d.approved_at && !pending" type="textarea" maxlength="4000" v-model="note" placeholder="补充审查说明（选填）" />
        <div v-for="(issue,i) in d.review.issues" :key="i" class="spread hr">
          <div><el-tag :type="issue.blocking?'danger':'warning'">{{ issue.kind }}</el-tag>　{{ title(issue.cid) }}<p>{{ issue.detail }}</p></div>
          <div class="line">
            <el-button link type="primary" @click="go(issue.kind==='缺件待办'?3:4,issue.cid)">定位章节</el-button>
            <el-button v-if="editable" link type="danger" @click="sendBack(issue.cid,issue.detail)">退回修改</el-button>
          </div>
        </div>
        <div v-for="c in d.chapters" :key="c.id" class="hr">
          <details>
            <summary>{{ c.title }}　V{{ d.sections[c.id].number }}　·　响应 {{ c.targets.length }} 项</summary>
            <p v-for="t in c.targets" :key="t.id">{{ t.title }}　{{ t.value }}</p>
            <div class="rich" v-html="c.fixed+d.sections[c.id].body" />
            <el-button v-if="editable" type="danger" plain @click="sendBack(c.id,'')">退回本章</el-button>
          </details>
        </div>
      </section>
      <section class="panel stack">
        <h3>审查记录</h3>
        <details v-for="(r,i) in [...(d.review.history||[])].reverse()" :key="i">
          <summary>{{ stamp(r.time) }}　{{ {check:'检查',return:'退回',approve:'通过',pending:'保留问题导出内部稿'}[r.action] }}　{{ r.cid?title(r.cid):'' }}　{{ r.note }}</summary>
          <p v-for="(issue,j) in r.issues" :key="j">{{ issue.kind }}　{{ issue.detail }}</p>
        </details>
      </section>
    </template>
    <template v-else>
      <section class="panel stack">
        <div class="spread"><h2>技术标 · {{ pending?'待完善内部稿':'内部初稿' }}</h2>
          <el-tag :type="pending?'warning':'success'">{{ pending?'审查未通过':'审查通过' }} · R{{ d.revision }}</el-tag>
        </div>
        <p>{{ d.lot.project_name }}　·　{{ d.lot.name }}　·　{{ stamp(d.approved_at || d.review.pending_at) }}</p>
        <div v-if="pending" class="notice">仍有 {{ hard }} 项必改问题。导出文件将标注审查未通过，并附问题清单。</div>
        <b>导出版式</b>
        <el-select v-model="layout" placeholder="标准版式">
          <el-option label="标准版式" value="" />
          <el-option v-for="o in layouts" :key="o.id" :label="o.label" :value="o.id"/>
        </el-select>
        <p>套用所选 Word 的页面、标题、正文样式和常规页眉页脚。正文规则沿用编制时的模板。复杂分节、文本框及浮动对象请在 Word 中核对。</p>
        <details v-for="c in d.chapters" :key="c.id" class="hr">
          <summary>{{ c.title }}　·　V{{ d.sections[c.id].number }}</summary>
          <div class="rich" v-html="c.fixed+d.sections[c.id].body"/>
        </details>
        <div class="line" v-if="user.can_export">
          <el-button type="primary" @click="download('docx')">确认导出 Word</el-button>
          <el-button @click="download('pdf')">确认导出 PDF</el-button>
        </div>
        <p v-else>当前账号没有导出权限。</p>
      </section>
      <section class="panel stack">
        <h3>导出记录</h3>
        <details v-for="row in d.exports" :key="row.id">
          <summary>{{ stamp(row.created_at) }}　{{ row.manifest.format.toUpperCase() }}　R{{ row.revision }}　{{ row.manifest.template }} {{ row.manifest.pending?'· 审查未通过':'' }}</summary>
          <p v-for="ch in row.manifest.chapters" :key="ch.id">{{ ch.title }}　V{{ ch.version }}</p>
        </details>
      </section>
    </template>
    <el-dialog v-model="compare" title="章节版本比对" width="min(1050px,95vw)">
      <div class="compare" v-if="old">
        <section><h3>历史 V{{ old.number }}</h3><div class="rich" v-html="old.payload.body"/></section>
        <section><h3>当前正文</h3><div class="rich" v-html="DOMPurify.sanitize(s.body)"/></section>
      </div>
      <template #footer>
        <el-button @click="compare=false">关闭</el-button>
        <el-button v-if="editable" type="primary" @click="restore">恢复为待确认草稿</el-button>
      </template>
    </el-dialog>
  </section>
  <p v-else>{{ busy?'正在读取章节…':'无法加载，请刷新重试。' }}</p>
</template>
<script setup>
import { computed, ref, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { editable, user } from '../../session'
import { api } from '../../api'
import TiptapEditor from '../../components/TiptapEditor.vue'
import { read, send, confirmAction, useAction, modes } from './shared'

const props=defineProps({base:String, screen:Number, facts:Array, layouts:Array})
const emit=defineEmits(['sync','inspect','navigate'])
const path=props.base+'/delivery'
const {busy,run}=useAction()
const uploading=ref(false)
const d=ref(null), cid=ref(''), s=ref(null), baseline=ref('')
const q=ref(''),group=ref('项目原文'),results=ref(null)
const groups=['项目原文','知识页','工艺工法','已确认经验','本标段经验']
const cover=ref(''), layout=ref(''), note=ref('')
const batchWriting=ref(false), batchMessage=ref(''), paused=ref(false)
const pending=computed(()=>!!d.value?.review.pending_at)
const hasBody=body=>!!new DOMParser().parseFromString(DOMPurify.sanitize(body),'text/html').body.textContent.trim()
const prepared=section=>section.outlined && hasBody(section.body)
const readyCount=computed(()=>Object.values(d.value.sections).filter(prepared).length)
const nextLabel=computed(()=>{
  if(props.screen===3) return d.value.stage>3&&!dirty.value?'进入分章编写 →':'确认全部依据并开始编写'
  if(d.value.stage>4&&!dirty.value) return '查看响应审查 →'
  return readyCount.value===d.value.chapters.length?'确认全稿并开始审查':'继续自动编写'
})
const instruction=ref(''), streaming=ref(false), candidate=ref(null)
const compare=ref(false), old=ref(null), editorKey=ref(0)
const stamp=time=>new Date(time).toLocaleString('zh-CN')
const actions={outline:'思路',write:'正文',revise:'改稿',lesson:'经验'}
const title=id=>d.value.chapters.find(c=>c.id===id)?.title
const done=id=>d.value.sections[id][props.screen===3?'verified':'confirmed']
const count=computed(()=>d.value.chapters.filter(c=>done(c.id)).length)
const chapter=computed(()=>d.value.chapters.find(c=>c.id===cid.value))
const bodyChanged=computed(()=>{
  if(!s.value)return false
  const last=d.value.sections[cid.value]
  return ['body','lesson','fills','manual_checked'].some(k=>JSON.stringify(s.value[k])!==JSON.stringify(last[k]))
})
const versions=computed(()=>d.value.versions.filter(v=>v.chapter_id===cid.value))
const hard=computed(()=>d.value.review.issues?.filter(i=>i.blocking).length || 0)
const dirty=computed(()=>d.value && (JSON.stringify(s.value)!==baseline.value || cover.value!==d.value.cover))
const outlineChanged=computed(()=>s.value.outline!==d.value.sections[cid.value].outline)
let controller=null
const needsLeave=()=>uploading.value||dirty.value||candidate.value||note.value
function warn(e){if(needsLeave()||streaming.value){e.preventDefault();e.returnValue=''}}
async function canLeave(){
  if(streaming.value || busy.value){ElMessage.warning('请先等待处理完成或停止生成');return false}
  if(needsLeave() && !await confirmAction('未保存内容及未采纳的候选稿将丢失。','确定离开？'))return false
  return true
}
defineExpose({canLeave})
function select(id){
  cid.value=id
  s.value=JSON.parse(JSON.stringify(d.value.sections[id]))
  baseline.value=JSON.stringify(s.value)
  instruction.value=''
  candidate.value=null
  results.value=null
  q.value=''
  editorKey.value++
}
async function choose(id){
  if(id!==cid.value && await canLeave())select(id)
}
async function go(screen,id=cid.value){
  if(!await canLeave())return
  select(id)
  emit('navigate',screen)
}
watch(()=>props.screen,()=>{
  select(cid.value)
  note.value=''
  cover.value=d.value.cover
})
async function refresh(nextId){
  let data=await read(path)
  if(data.stage===5 && editable.value && !data.review.issues){
    await send(path+'/review',{action:'check',revision:data.revision})
    data=await read(path)
  }
  if(!d.value)layout.value=data.lot.version_id||''
  d.value=data
  note.value=''
  cover.value=data.cover
  select(nextId||cid.value||data.chapters[0].id)
  emit('sync',data.revision,data.stage)
}
onMounted(()=>{
  window.addEventListener('beforeunload',warn)
  run(()=>refresh())
})
onUnmounted(()=>{controller?.abort();window.removeEventListener('beforeunload',warn)})
const advice=ref(null)
const assistLabel=computed(()=>({3:'技能辅助核验',5:'技能逐章复核',6:'技能导出预检'})[props.screen])
watch([cid,layout,()=>props.screen,()=>d.value?.revision],()=>{advice.value=null})
function adoptBasis(){
  const text=[s.value.basis,advice.value.text].filter(Boolean).join('\n')
  if(text.length>3000)return ElMessage.warning('合并后超过 3000 字，请手动选取建议')
  s.value.basis=text
  advice.value=null
}
async function advise(){
  const scope=props.screen===6?'已保存的封面、目录、工程事实和版本清单':'本章已保存的资料、要求、模板、事实及相关正文'
  if(!await confirmAction('匹配到技能后，会将'+scope+'和技能指令发送至 DeepSeek。结果仅供人工核对。',assistLabel.value))return
  run(async()=>{
    advice.value=null
    const payload={stage:'S'+props.screen,revision:d.value.revision,chapter:cid.value,layout:layout.value||null}
    const res=(await api.post('/v2/'+path+'/advice',payload,{timeout:850000})).data
    if(res.text)advice.value=res
    else ElMessage.info('未匹配到已发布技能，请联系管理员核对阶段、工程类别及关键词')
  })
}
function lookup(){
  run(async()=>{results.value=await read(path+'/search?group='+encodeURIComponent(group.value)+'&q='+encodeURIComponent(q.value))})
}
async function change(route,body,method='put',advance=false){
  if(candidate.value || streaming.value)return ElMessage.warning('请先采纳或放弃候选稿')
  await run(async()=>{
    await send(path+route,{...body,revision:d.value.revision},method)
    const mode=props.screen===3?'verified':'confirmed'
    const next=advance?d.value.chapters.find(c=>c.id!==cid.value&&!d.value.sections[c.id][mode]):null
    await refresh(next?.id)
    ElMessage({type:'success',grouping:true,duration:1500,message:advance?'已确认'+(next?'，已切换至下一待办章节':''):'操作已保存'})
    if(advance&&!next && d.value.stage>props.screen){
      if(d.value.stage===4)select(d.value.chapters.find(c=>!d.value.sections[c.id].confirmed)?.id||cid.value)
      emit('navigate',d.value.stage)
    }
    if(body.action==='return'){select(body.chapter);emit('navigate',4)}
    if(['approve','pending'].includes(body.action))emit('navigate',6)
  })
}
function verify(confirm){
  if(s.value.todos.some(t=>!t.text.trim()))return ElMessage.warning('请补齐待办名称')
  change('/'+cid.value+'/evidence',{confirm,basis:s.value.basis,todos:s.value.todos,references:s.value.refs.map(r=>r.id)},'put',confirm)
}
function saveOutline(confirm){
  change('/'+cid.value+'/outline',{confirm,text:s.value.outline})
}
function saveDraft(confirm){
  if(!confirm&&!dirty.value)return
  const {body,lesson,manual_checked,fills}=s.value
  change('/'+cid.value+'/draft',{confirm,body,lesson,manual_checked,fills},'put',confirm)
}
function showVersion(v){
  run(async()=>{old.value=await read(path+'/versions/'+v.id);compare.value=true})
}
async function restore(){
  if(!await confirmAction('将覆盖当前草稿，保留历史版本，使用当前核验资料重新确认。','恢复版本？'))return
  compare.value=false
  change('/'+cid.value+'/restore/'+old.value.id,{},'post')
}
function stop(){controller?.abort()}
async function uploadImage(file){
  if(busy.value || streaming.value || candidate.value){
    ElMessage.warning('请等待当前操作完成')
    return
  }
  if(file.size>10*1024*1024){
    ElMessage.warning('图片不能超过 10 MB')
    return
  }
  const form=new FormData()
  form.append('file',file,'image')
  let url
  await run(async()=>{
    uploading.value=true
    try{
      url=(await send(path+'/'+cid.value+'/images',form)).url
    }finally{
      uploading.value=false
    }
  })
  return url
}
function chapterHtml(markup){
  // 只渲染当前章节接口生成的图片地址。无法识别的图片保留可见图位。
  const template=document.createElement('template')
  template.innerHTML=DOMPurify.sanitize(markup,{
    FORBID_TAGS:['a','svg','style','video','audio','iframe','form','source','picture'],
    FORBID_ATTR:['srcset']
  })
  const [,projectId,,lotId]=props.base.split('/')
  const prefix=`/uploads/s4/${projectId}/${lotId}/${cid.value}/`
  for(const img of template.content.querySelectorAll('img')){
    const src=img.getAttribute('src') || ''
    if(!src.startsWith(prefix) || !/^\d{6}\/[a-f0-9]{32}_image\.png$/.test(src.slice(prefix.length))){
      img.replaceWith('[待补充] 请插入本章图片')
    }else{
      const safe=document.createElement('img')
      safe.setAttribute('src',src)
      safe.alt=img.alt || '章节插图'
      img.replaceWith(safe)
    }
  }
  return template.innerHTML
}
function html(text){
  return chapterHtml(marked.parse(text))
}
async function generate(action){
  if(busy.value)return
  if(dirty.value || candidate.value)return ElMessage.warning('请先保存修改，或处理现有候选稿')
  if(!await confirmAction('会将本章依据、标段事实、要求、模板内容及相关已保存稿件发送给已配置的 DeepSeek。','生成'+actions[action]+'？'))return
  try{await streamCandidate(action)}catch(e){
    if(e.name!=='AbortError') ElMessage.error(e.message)
  }
}
async function streamCandidate(action){
  const keepImages=action==='revise' && s.value.body.includes('<img')
  controller=new AbortController()
  streaming.value=true
  candidate.value={action,text:'',html:'<p></p>',complete:false}
  await nextTick()
  if(!batchWriting.value) document.querySelector('.proposal')?.scrollIntoView({block:'center'})
  try{
    const response=await fetch('/api/v2/'+path+'/'+cid.value+'/generate',{method:'POST',signal:controller.signal,
      headers:{'Content-Type':'application/json'},body:JSON.stringify({action,instruction:instruction.value,revision:d.value.revision})})
    if(!response.ok)throw new Error((await response.json()).detail||'生成失败')
    const reader=response.body.getReader(), decoder=new TextDecoder()
    let tail='',last=0,done=false
    while(!done){
      const part=await reader.read()
      if(part.done)break
      tail+=decoder.decode(part.value,{stream:true})
      const records=tail.split('\n\n')
      tail=records.pop()
      for(const record of records){
        if(!record.startsWith('data: '))continue
        const msg=JSON.parse(record.slice(6))
        if(msg.error)throw new Error(msg.error)
        if(msg.done){
          if(keepImages){
            if(!msg.html)throw new Error('未收到保图改稿，已保留原稿')
            const markup=DOMPurify.sanitize(msg.html)
            const sources=body=>{
              const doc=document.createElement('template')
              doc.innerHTML=body
              return [...doc.content.querySelectorAll('img')].map(img=>img.getAttribute('src'))
            }
            if(JSON.stringify(sources(markup))!==JSON.stringify(sources(s.value.body))){
              throw new Error('改稿图片与原稿不一致，已保留原稿')
            }
            candidate.value.html=markup
          }
          done=true
          break
        }
        candidate.value.text+=msg.text
        if(Date.now()-last>300 && ['write','revise'].includes(action)){
          candidate.value.html=html(candidate.value.text)
          last=Date.now()
        }
      }
    }
    if(!done||(!keepImages&&!candidate.value.text.trim()))throw new Error('未收到完整候选稿，请重试')
    if(!keepImages)candidate.value.html=html(candidate.value.text)
    candidate.value.complete=true
  }catch(e){
    candidate.value=null
    throw e
  }finally{streaming.value=false;controller=null}
}
async function persist(route,body={},method='put'){
  const result=await send(path+route,{...body,revision:d.value.revision},method)
  d.value.revision=result.revision
  d.value.stage=result.stage
  emit('sync',result.revision,result.stage)
}
function draftFields(){
  const {body,lesson,manual_checked,fills}=s.value
  return {body,lesson,manual_checked,fills}
}
async function saveActive(){
  if(!dirty.value)return
  if(props.screen===3){
    const {refs,basis,todos}=s.value
    await persist('/'+cid.value+'/evidence',{references:refs.map(r=>r.id),basis,todos:todos.filter(t=>t.text.trim())})
  }else{
    if(outlineChanged.value) await persist('/'+cid.value+'/outline',{text:s.value.outline,confirm:!!s.value.outline.trim()})
    if(bodyChanged.value) await persist('/'+cid.value+'/draft',draftFields())
  }
  await refresh()
}
async function advanceStage(){
  if(busy.value || streaming.value || candidate.value)return
  await run(async()=>{
    await saveActive()
    if(d.value.stage>props.screen){
      emit('navigate',props.screen+1)
      return
    }
    if(props.screen===3){
      await persist('/confirm-evidence',{},'post')
      await refresh()
      emit('navigate',4)
      await nextTick()
    }else if(readyCount.value===d.value.chapters.length){
      await persist('/confirm-drafts',{},'post')
      await refresh()
      emit('navigate',5)
      return
    }
    await writeMissing()
  })
}
function localDraft(c){
  const lines=[...c.targets.map(t=>t.value||t.title),...s.value.refs.map(r=>r.text)]
  return ['[待补充] 以下内容为本章依据摘录，尚未编写技术响应。',...new Set(lines)]
    .map(text=>{const p=document.createElement('p');p.textContent=text;return p.outerHTML}).join('')
}
async function writeMissing(){
  batchWriting.value=true
  paused.value=false
  const start=cid.value
  try{
    for(const [i,c] of d.value.chapters.entries()){
      if(paused.value)break
      if(prepared(d.value.sections[c.id]))continue
      select(c.id)
      const prefix='第 '+(i+1)+' / '+d.value.chapters.length+' 章 · '+c.title+' · '
      if(!s.value.outlined){
        batchMessage.value=prefix+'准备编写思路'
        if(!s.value.outline.trim()){
          if(user.value.can_ai){
            await streamCandidate('outline')
            accept()
          }else s.value.outline='依据已确认的标段事实和本章要求整理《'+c.title+'》，缺少的资料保留待补充标记。'
        }
        await persist('/'+c.id+'/outline',{text:s.value.outline,confirm:true})
        s.value.outlined=true
      }
      if(!hasBody(s.value.body)){
        batchMessage.value=prefix+'编写正文'
        if(user.value.can_ai){
          await streamCandidate('write')
          accept()
        }else s.value.body=localDraft(c)
        if(!hasBody(s.value.body))throw new Error('未生成有效正文')
        await persist('/'+c.id+'/draft',draftFields())
      }
      d.value.sections[c.id]={...s.value}
    }
    if(!paused.value) ElMessage.success('各章草稿已保存，可修改或直接确认全稿')
  }catch(e){
    if(e.response)throw e
    ElMessage.warning('自动编写已暂停。'+e.message+'，已保存章节可保留并继续。')
  }finally{
    candidate.value=null
    batchWriting.value=false
    await refresh(paused.value?cid.value:start)
  }
}
function accept(){
  const {action,text,html:markup}=candidate.value
  if(action==='outline')s.value.outline=text
  else if(action==='lesson')s.value.lesson=text
  else {s.value.body=markup;editorKey.value++}
  candidate.value=null
}
async function sendBack(id,reason){
  const result=await ElMessageBox.prompt('请填写退回意见',title(id),{inputValue:reason,inputPattern:/\S/,confirmButtonText:'退回',cancelButtonText:'取消'}).catch(()=>null)
  if(result)review('return',id,result.value)
}
async function review(action,chapter=null,message=note.value){
  if(cover.value!==d.value.cover)return ElMessage.warning('请先保存封面修改')
  change('/review',{action,chapter,note:message},'post')
}
async function download(fmt){
  run(async()=>{
    try{
      const res=await api.get('/v2/'+path+'/export/'+fmt,{timeout:150000,responseType:'blob',
        params:{revision:d.value.revision,layout:layout.value||undefined}})
      const a=document.createElement('a')
      a.href=URL.createObjectURL(res.data)
      a.download=d.value.lot.project_name+'-'+d.value.lot.name+(pending.value?'-待完善内部稿-R':'-内部初稿-R')+d.value.revision+'.'+fmt
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
      await refresh()
    }catch(err){
      if(err.response?.data instanceof Blob){
        const data=await err.response.data.text()
        try{ElMessage.error(JSON.parse(data).detail)}catch{ElMessage.error('导出失败')}
      }else throw err
    }
  })
}
</script>
<style scoped>
.production .split{margin-top:0}
.chapters,.results{max-height:43vh;overflow:auto}
.production aside{position:sticky;top:12px;max-height:92vh;overflow:auto}
.production .grow{flex:1;min-width:150px}
.notice{padding:12px;background:#fff4d8;color:#934e12;border-radius:8px}
.keep,.rich{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.85}
.rich{padding:12px 0;overflow:auto}
.rich :deep(table){border-collapse:collapse}
.rich :deep(td),.rich :deep(th){border:1px solid var(--line-strong);padding:5px}
.editor-box{border:1px solid var(--line-strong);border-radius:8px;overflow:auto;height:390px}
.editor-box :deep(.toolbar){margin:0}
.compare{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.compare section{overflow:auto;max-height:60vh}
summary{cursor:pointer;font-weight:600}
details[open] summary{margin-bottom:10px;color:var(--brand)}
@media(max-width:980px){.production aside{position:static}}
</style>
