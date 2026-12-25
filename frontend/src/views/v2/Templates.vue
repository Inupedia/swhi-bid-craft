<template>
  <main class="v2" v-loading="busy">
    <router-link v-if="route.query.pid" class="crumb" :to="{path:'/workspace2/'+route.query.pid,query:{lot:route.query.lot}}">← 返回标段设置</router-link>
    <header class="spread">
      <div><h1>投标模板库</h1><p>上传 Word，校对目录与编写规则。发布后，可在首页2按标段选用。</p></div>
      <el-button v-if="editable" type="primary" @click="upload()">＋ 上传模板</el-button>
    </header>
    <div class="spread toolbar">
      <div class="line">
        <el-select style="width:185px" v-model="filter" clearable placeholder="全部模板类别">
          <el-option v-for="(label,key) in categories" :key="key" :value="key" :label="label" />
        </el-select>
        <el-input style="width:280px" v-model="q" placeholder="搜索模板、工程类别或项目" clearable />
      </div>
      <span class="muted">共 {{ filtered.length }} 份模板</span>
    </div>
    <div class="stack">
      <section class="panel stack" v-for="t in filtered" :key="t.id">
        <div class="spread">
          <div class="line">
            <h2>{{ t.name }}</h2><span class="pill">{{ categories[t.category] }}</span>
            <el-tag v-if="!t.active" type="info">已停用</el-tag>
          </div>
          <div class="line" v-if="editable">
            <el-button v-if="t.active && t.versions[0].published_at" plain type="primary" size="small" @click="upload(t)">创建新版</el-button>
            <el-button link @click="toggle(t)">{{ t.active?'停用':'启用' }}</el-button>
          </div>
        </div>
        <p>{{ t.kind || '通用工程' }}　·　{{ t.scope_name ? '专属项目　'+t.scope_name : '当前账号全部测试项目' }}</p>
        <div v-for="v in t.versions" class="spread hr" :key="v.id">
          <div class="line">
            <b>V{{ v.number }}</b>
            <el-tag :type="v.published_at?'success':'warning'">{{ v.published_at?'已发布':'草稿' }}</el-tag>
            <span class="muted">{{ v.filename }}　·　{{ v.count }} 段 {{ v.published_at?'　·　'+date(v.published_at):'' }}</span>
          </div>
          <el-button type="primary" link @click="open(v.id)">{{ t.active && !v.published_at && editable ? '继续校对' : '查看版本' }} →</el-button>
        </div>
      </section>
      <section class="panel empty" v-if="!busy && !filtered.length">
        <h2>{{ templates.length ? '没有匹配的模板' : '从一份 Word 模板开始' }}</h2>
        <p>{{ templates.length ? '请调整筛选条件。' : '本地识别标题、段落、表格和变量。原件会随版本保留，不会写入基础版知识库。' }}</p>
        <el-button v-if="!templates.length && editable" type="primary" @click="upload()">上传第一份模板</el-button>
      </section>
    </div>
    <el-dialog v-model="visible" :title="target?'创建模板新版':'上传投标模板'" width="min(540px,94vw)" destroy-on-close>
      <label class="v2-field">Word 原件（.docx，最大 25 MB）
        <input type="file" accept=".docx" @change="pick" />
      </label>
      <p class="hint" v-if="target">未选文件时，复制最新发布版本及其校对结果。上传新原件会重新解析。已绑定的项目不受影响。</p>
      <template v-else>
        <label class="v2-field">模板名称<el-input v-model="form.name" maxlength="160" placeholder="输入模板名称" /></label>
        <div class="v2-field">模板类别
          <el-select v-model="form.category">
            <el-option v-for="(label,key) in categories" :key="key" :value="key" :label="label" />
          </el-select>
        </div>
        <label class="v2-field">工程类别<el-input v-model="form.kind" maxlength="80" placeholder="如水库工程，留空为通用" /></label>
        <div class="v2-field">适用范围
          <el-select filterable v-model="form.scope_id" :clearable="form.category!=='owner'" :placeholder="form.category==='owner'?'请选择专属测试项目':'当前账号全部测试项目'">
            <el-option v-for="p in projects" :key="p.id" :value="p.id" :label="p.name" />
          </el-select>
          <p v-if="form.scope_id">项目专属模板随所属项目一同删除。</p>
          <p v-else-if="form.category==='owner'">招标人指定模板必须关联一个首页2项目。</p>
        </div>
      </template>
      <template #footer>
        <el-button @click="visible=false">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!target && (!file || !form.name?.trim() || (form.category==='owner' && !form.scope_id))" @click="submit">创建草稿并校对</el-button>
      </template>
    </el-dialog>
  </main>
</template>
<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { editable } from '../../session'
import { read, send, categories, useAction, confirmAction, date } from './shared'
const route=useRoute(), router=useRouter(), {busy,run}=useAction()
const projects=ref([]), templates=ref([]), filter=ref(''), q=ref('')
const file=ref(null), form=ref({}), target=ref(null), visible=ref(false)
const filtered=computed(()=>templates.value.filter(t=>(!filter.value||filter.value===t.category) &&
  [t.name,t.scope_name,t.kind].join(' ').toLowerCase().includes(q.value.trim().toLowerCase())))
const open=id=>router.push({path:'/templates/'+id,query:route.query})
async function load(){
  const [list,items]=await Promise.all([read('templates'),read('projects')])
  templates.value=list
  projects.value=items
}
onMounted(()=>run(load))
function upload(t=null) {
  target.value=t
  form.value={name:'',category:'company',kind:'',scope_id:null}
  file.value=null
  visible.value=true
}
function pick(event){
  const f=event.target.files[0]
  file.value=null
  if(!f) return
  if(!/\.docx$/i.test(f.name)||f.size>25*1024*1024){
    event.target.value=''
    return ElMessage.warning('请选择不超过 25 MB 的 .docx 文件')
  }
  file.value=f
  if(!form.value.name) form.value.name=f.name.slice(0,-5).slice(0,160)
}
function submit(){
  run(async()=>{
    const body=new FormData()
    if(file.value) body.append('file',file.value)
    if(!target.value) for(const [key,value] of Object.entries(form.value)) if(value) body.append(key,value)
    const res=await send(target.value?'templates/'+target.value.id+'/versions':'templates',body)
    visible.value=false
    open(res.version_id)
  })
}
async function toggle(t) {
  if(t.active && !await confirmAction('只影响新绑定，历史绑定仍然保留。','停用这份模板？')) return
  run(async()=>{await send('templates/'+t.id,{active:!t.active},'patch'); await load()})
}
</script>
