<template>
  <main class="v2" v-loading="busy">
    <router-link class="crumb" :to="{path:'/templates',query:route.query}">← 返回投标模板库</router-link>
    <template v-if="doc">
      <header class="spread">
        <div>
          <div class="line">
            <h1>{{ doc.name }}</h1><span class="pill">V{{ doc.number }} · {{ doc.published_at?'已发布':'草稿' }}</span>
          </div>
          <p>{{ categories[doc.category] }}　·　{{ doc.filename }}
            <a v-if="user.can_export" :href="'/api/v2/'+path+'/original'" download>下载原件</a>
          </p>
        </div>
        <div class="line" v-if="canEdit">
          <span class="muted">{{ dirty?'有未保存修改':'已保存' }}</span>
          <el-button link type="danger" @click="discard">丢弃草稿</el-button>
          <el-button :disabled="!dirty" @click="save(false)">保存草稿</el-button>
          <el-button type="primary" @click="save(true)">发布版本</el-button>
        </div>
      </header>
      <div class="hint toolbar">
        结构预览保留标题、段落和表格文字，图片及原始版式保存在 Word 原件中。可用【项目名称】等标记设置变量。内容规则供后续编写使用。
      </div>
      <div class="split">
        <aside class="panel stack outline">
          <h3>目录 · {{ headings.length }}</h3>
          <div class="scroll">
            <p v-if="!headings.length">暂无标题。将段落设为相应标题级别，即可加入目录。</p>
            <button class="side-link" v-for="i in headings" :key="i"
              :style="{paddingLeft:8+(doc.blocks[i].level-1)*12+'px'}"
              :title="doc.blocks[i].text" @click="jump(i)">{{ doc.blocks[i].text || '空标题' }}</button>
          </div>
          <div class="hr"><h3>事实变量 · {{ variables.length }}</h3>
            <p v-if="!variables.length">暂无变量</p>
            <button class="side-link" v-for="[key,i] in variables" :key="key" @click="jump(i)">{{ key }}</button>
          </div>
        </aside>
        <section class="stack" ref="content">
          <div class="spread">
            <h3>{{ canEdit?'模板校对':'版本预览' }} · 共 {{ doc.blocks.length }} 段</h3>
            <el-pagination small layout="prev, pager, next" :pager-count="5" :page-size="size"
              v-model:current-page="page" :total="doc.blocks.length" @change="toTop" />
          </div>
          <article v-for="(b,j) in visible" :key="start+j" :id="'block-'+(start+j)" class="panel stack" :class="{heading:b.level}">
            <div class="spread">
              <div class="line">
                <span class="muted">{{ start+j+1 }} {{ b.table?'· 表格':'' }}</span>
                <template v-if="canEdit">
                  <el-select v-model="b.level" style="width:115px" aria-label="标题层级">
                    <el-option label="正文" :value="0" />
                    <el-option v-for="n in 9" :key="n" :label="n+' 级标题'" :value="n" />
                  </el-select>
                  <el-select v-model="b.mode" style="width:130px" aria-label="内容规则">
                    <el-option v-for="(name,key) in modes" :key="key" :value="key" :label="name" />
                  </el-select>
                </template>
                <span v-else class="pill">{{ b.level?b.level+' 级标题':'正文' }} · {{ modes[b.mode] }}</span>
              </div>
              <div class="line" v-if="canEdit">
                <el-button link type="primary" @click="insert(start+j)">下方插入</el-button>
                <el-button link type="danger" :disabled="doc.blocks.length===1" @click="remove(start+j)">删除</el-button>
              </div>
            </div>
            <el-input v-if="canEdit" v-model="b.text" type="textarea" :autosize="{minRows:1,maxRows:10}" maxlength="100000"
              placeholder="输入段落内容，变量可写成【项目名称】" />
            <div v-else class="pre">{{ b.text }}</div>
            <p v-if="b.mode==='variable' && !tokens(b.text).length" class="warning">此段尚未设置变量，请添加占位符。</p>
          </article>
          <el-pagination v-if="doc.blocks.length>size" layout="prev, pager, next" :page-size="size" :pager-count="5"
            v-model:current-page="page" :total="doc.blocks.length" @change="toTop" />
        </section>
      </div>
    </template>
  </main>
</template>
<script setup>
import { computed, ref, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElMessage } from 'element-plus'
import { editable, user } from '../../session'
import { read, send, useAction, confirmAction, categories, modes } from './shared'

const router=useRouter(), route=useRoute(), path='versions/'+route.params.id, {busy,run}=useAction()
const doc=ref(null), dirty=ref(false), page=ref(1), size=16, content=ref(null)
const start=computed(()=>(page.value-1)*size)
const visible=computed(()=>doc.value.blocks.slice(start.value,start.value+size))
const canEdit=computed(()=>editable.value && doc.value.active && !doc.value.published_at)
const headings=computed(()=>doc.value.blocks.flatMap((b,i)=>b.level?[i]:[]))
function tokens(text){
  return [...text.matchAll(/【([^【】\n]{1,48})】|\{\{([^{}\n]{1,48})\}\}|\$\{([^{}\n]{1,48})\}/g)]
    .map(m=>(m[1]||m[2]||m[3]).trim()).filter(Boolean)
}
const variables=computed(()=>{
  const vars=new Map()
  doc.value.blocks.forEach((b,i)=>{
    if(b.mode==='variable') for(const key of tokens(b.text)) if(!vars.has(key)) vars.set(key,i)
  })
  return [...vars]
})
watch(doc,(value,old)=>{ if(old && old===value) dirty.value=true },{deep:true})
function warn(e){ if(dirty.value){e.preventDefault(); e.returnValue=''} }
onMounted(()=>{
  window.addEventListener('beforeunload',warn)
  run(async()=>{doc.value=await read(path)})
})
onUnmounted(()=>window.removeEventListener('beforeunload',warn))
onBeforeRouteLeave(()=>!dirty.value||confirmAction('草稿有未保存修改，离开后将丢失。','确定离开？'))
function toTop(){ content.value?.scrollIntoView({block:'start'}) }
async function jump(i){
  page.value=Math.floor(i/size)+1
  await nextTick()
  const el=document.getElementById('block-'+i)
  el?.scrollIntoView({block:'center'})
  el?.animate([{background:'#d7e7ff'},{background:'#fff'}],1000)
}
function insert(i){
  doc.value.blocks.splice(i+1,0,{text:'',level:0,mode:'fixed',table:false})
  jump(i+1)
}
async function remove(i){
  if(await confirmAction('只删除当前草稿中的内容，原件保留。','删除第 '+(i+1)+' 段？')){
    doc.value.blocks.splice(i,1)
    page.value=Math.min(page.value,Math.ceil(doc.value.blocks.length/size))
  }
}
async function discard(){
  if(!await confirmAction('此草稿及对应原件将被删除。其他已发布版本不受影响。','丢弃草稿？')) return
  run(async()=>{
    await send(path+'?revision='+doc.value.revision,null,'delete')
    dirty.value=false
    await router.replace({path:'/templates',query:route.query})
  })
}
async function save(publish){
  const {blocks,revision}=doc.value
  const invalid=blocks.findIndex(b=>!b.text.trim() || (publish && b.mode==='variable' && !tokens(b.text).length))
  if(invalid!==-1){ await jump(invalid); return ElMessage.warning('请补齐第 '+(invalid+1)+' 段的内容或变量') }
  if(publish && !await confirmAction('发布后此版本不可修改，可创建新版继续校对。请确认已核对历史项目数据。','发布 V'+doc.value.number+'？')) return
  run(async()=>{
    doc.value=await send(path,{blocks,revision,publish},'put')
    dirty.value=false
    ElMessage.success(publish?'版本已发布，可在首页2绑定':'草稿已保存')
  })
}
</script>
<style scoped>
a[download] { margin-left:8px; color:var(--brand); text-decoration:none }
.outline { position:sticky; top:16px; max-height:calc(100vh - 45px); overflow:auto }
.scroll { max-height:48vh; overflow:auto }
.heading { border-left:3px solid var(--brand) }
.pre { white-space:pre-wrap }
.heading .pre { font-size:17px; font-weight:bold }
.warning { color:#a4570a }
@media(max-width:980px){ .outline { position:static; max-height:260px } }
</style>
