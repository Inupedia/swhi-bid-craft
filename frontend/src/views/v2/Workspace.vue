<template>
  <main class="v2" v-loading="busy">
    <router-link class="crumb" to="/home2">← 返回首页2</router-link>
    <template v-if="project && lot">
      <header class="line"><h1>{{ project.name }}</h1><span class="pill">测试版</span></header>
      <p>{{ project.kind }} {{ project.description }}</p>
      <div class="panel toolbar stack">
        <Steps :stage="form.stage" />
        <div class="spread">
          <div class="line">
            <b>当前标段</b>
            <el-select style="width:220px" :model-value="lot.id" @change="id=>choose(project.lots.find(l=>l.id===id))">
              <el-option v-for="l in project.lots" :key="l.id" :label="l.name" :value="l.id" />
            </el-select>
            <span class="muted">{{ lot.template_name ? lot.template_name+' · V'+lot.number : '未绑定模板' }}</span>
          </div>
          <el-button type="primary" plain @click="toggleSettings">{{ settings?'返回读标与策划':'标段设置与模板' }}</el-button>
        </div>
      </div>
      <Workflow :layouts="options" v-if="!settings" :key="lot.id" ref="workflow" :path="path+'/lots/'+lot.id"
        @progress="syncProgress" @assigned="id=>run(()=>load(id))" />
      <div v-else class="split">
        <section class="panel stack">
          <h3>项目标段</h3>
          <div><button v-for="l in project.lots" class="side-link" :class="{selected:l.id===lot.id}"
            :key="l.id" :title="l.name" @click="choose(l)">{{ l.name }}</button></div>
          <el-button v-if="editable" @click="add">＋ 添加标段</el-button>
        </section>
        <section class="panel stack">
          <div class="spread">
            <h2>标段编制设置</h2>
            <el-button type="primary" link @click="openLibrary">投标模板库 →</el-button>
          </div>
          <div>
            <label class="v2-field">标段名称<el-input v-model="form.name" maxlength="120" :disabled="!editable" /></label>
            <label class="v2-field">当前阶段
              <strong>{{ stages[form.stage-1] }} · 根据读标与策划确认结果更新</strong>
              <span class="muted">{{ stageNotes[form.stage-1] }}</span>
            </label>
            <div class="v2-field">投标模板与版本
              <el-select clearable filterable v-model="form.version_id" placeholder="不绑定模板" :disabled="!editable">
                <el-option v-for="opt in options" :key="opt.id" :value="opt.id" :label="opt.label" />
              </el-select>
              <p>仅显示已发布且适用于本项目的模板。发布新版不会自动更换已绑定版本。</p>
            </div>
          </div>
          <div class="spread hr">
            <span class="muted">{{ dirty ? '尚未保存' : '已与项目同步' }}</span>
            <el-button v-if="editable" type="primary" :disabled="!dirty || !form.name.trim()" @click="save">保存标段设置</el-button>
          </div>
          <div class="stack hr" v-if="preview">
            <h3>{{ preview.name }} · V{{ preview.number }}　目录预览</h3>
            <p v-if="!headings.length">此版本未设置标题。</p>
            <div v-for="(b,i) in headings" :key="i" :style="{paddingLeft:(b.level-1)*14+'px'}">{{ b.text }}</div>
          </div>
        </section>
      </div>
    </template>
    <p v-else-if="!busy">项目不存在或未能加载。</p>
  </main>
</template>
<script setup>
import { computed, ref, onMounted, watch } from 'vue'
import { useRouter, useRoute, onBeforeRouteLeave } from 'vue-router'
import { ElMessageBox, ElMessage } from 'element-plus'
import { editable } from '../../session'
import { read, send, useAction, confirmAction, stages, stageNotes } from './shared'
import Steps from './Steps.vue'
import Workflow from './Workflow.vue'

const route=useRoute(), router=useRouter(), {busy,run}=useAction()
const path='projects/'+route.params.id
const settings=ref(false), workflow=ref(null)
function syncProgress(stage){
  lot.value.stage=stage
  form.value.stage=stage
}
async function toggleSettings(){
  if(!await canLeave())return
  if(dirty.value) select(lot.value)
  settings.value=!settings.value
}
const project=ref(null), templates=ref([]), lot=ref(null), form=ref({}), preview=ref(null)
const headings=computed(()=>preview.value?.blocks.filter(b=>b.level) || [])
const options=computed(()=>templates.value.flatMap(t=>t.versions
  .filter(v=>v.id===lot.value.version_id || (v.published_at && t.active && (!t.scope_id || t.scope_id===project.value.id)))
  .map(v=>({id:v.id,label:t.name+' · V'+v.number+(t.active?'':'（已停用）')}))))
const dirty=computed(()=>lot.value && (lot.value.name!==form.value.name || lot.value.stage!==form.value.stage ||
  lot.value.version_id!==(form.value.version_id||null)))
const canLeave=async()=>workflow.value ? await workflow.value.canLeave() : !dirty.value || confirmAction('未保存的标段设置将丢失。','确定离开？')
onBeforeRouteLeave(canLeave)
function select(l) {
  lot.value=l
  form.value={name:l.name,stage:l.stage,version_id:l.version_id}
  router.replace({query:{lot:l.id}})
}
async function choose(l) { if(await canLeave()) select(l) }
async function load(id) {
  const [p,items]=await Promise.all([read(path),read('templates')])
  project.value=p
  templates.value=items
  select(p.lots.find(l=>l.id===id)||p.lots[0])
}
onMounted(()=>run(()=>load(route.query.lot)))
watch(()=>form.value.version_id,async id=>{
  preview.value=null
  if(!id) return
  try { const data=await read('versions/'+id); if(id===form.value.version_id) preview.value=data }
  catch { ElMessage.error('无法加载模板预览') }
})
async function add() {
  if(!await canLeave()) return
  const result=await ElMessageBox.prompt('请输入标段名称','添加标段',{inputPattern:/^.{1,120}$/,inputErrorMessage:'请输入 1 至 120 个字符', confirmButtonText:'添加',cancelButtonText:'取消'}).catch(()=>null)
  if(result) run(async()=>{ const l=await send(path+'/lots',{name:result.value}); await load(l.id) })
}
function openLibrary() { router.push({path:'/templates',query:{pid:project.value.id,lot:lot.value.id}}) }
async function save(){
  if(lot.value.name!==form.value.name && !await confirmAction('更名后须重新核对现有资料的适用范围，已确认的读标和策划将转为草稿。','确认更名？')) return
  if(lot.value.version_id!==form.value.version_id && lot.value.stage>=3 &&
    !await confirmAction('当前标段的目录和分配将转为待复核草稿。','确认变更模板？')) return
  run(async()=>{
    await send(path+'/lots/'+lot.value.id,{...form.value,version_id:form.value.version_id||null},'put')
    await load(lot.value.id)
    settings.value=false
    ElMessage.success('标段设置已保存')
  })
}
</script>
