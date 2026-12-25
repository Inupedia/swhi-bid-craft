<template>
  <main class="v2" v-loading="busy">
    <header class="spread">
      <div>
        <div class="line"><h1>首页2</h1><span class="pill">测试版</span></div>
        <p>独立管理测试项目和标段，进度随读标和策划确认更新，原首页的项目保持不变。</p>
      </div>
      <div class="line">
        <el-button @click="router.push('/templates')">投标模板库</el-button>
        <el-button v-if="editable" type="primary" @click="edit()">＋ 新建项目</el-button>
      </div>
    </header>
    <div class="spread toolbar">
      <h3>测试项目 · {{ filtered.length }}</h3>
      <el-input style="width:300px" v-model="q" placeholder="搜索项目、工程类别或标段" clearable />
    </div>
    <div class="stack">
      <article v-for="p in filtered" :key="p.id" class="panel stack">
        <div class="spread">
          <div>
            <div class="line">
              <router-link class="title-link" :to="'/workspace2/'+p.id">{{ p.name }}</router-link>
              <span class="pill" v-if="p.kind">{{ p.kind }}</span>
            </div>
            <p v-if="p.description">{{ p.description }}</p>
          </div>
          <div class="line">
            <span class="muted">{{ date(p.updated_at) }} 更新</span>
            <el-button v-if="editable" link type="primary" @click="edit(p)">编辑</el-button>
            <el-button v-if="editable" link type="danger" @click="remove(p)">删除</el-button>
          </div>
        </div>
        <div class="stack hr" v-for="lot in p.lots" :key="lot.id">
          <div class="spread">
            <div class="line"><strong>{{ lot.name }}</strong>
              <span class="muted">{{ lot.template_name ? lot.template_name+' · V'+lot.number : '未绑定模板' }}</span>
            </div>
            <el-button type="primary" plain size="small" @click="router.push('/workspace2/'+p.id+'?lot='+lot.id)">进入工作台 →</el-button>
          </div>
          <Steps :stage="lot.stage" />
        </div>
      </article>
      <section v-if="!filtered.length && !busy" class="panel empty">
        <h2>{{ q ? '没有匹配的项目' : '还没有测试项目' }}</h2>
        <p>{{ q ? '换个关键词试试。' : '新建项目后，可以为各标段选择不同的投标模板，核对招标文件与评分要求。' }}</p>
        <el-button v-if="editable && !q" type="primary" @click="edit()">创建第一个测试项目</el-button>
      </section>
    </div>
    <el-dialog v-model="visible" :title="form.id ? '编辑测试项目' : '新建测试项目'" width="min(510px,94vw)">
      <label class="v2-field">项目名称<el-input v-model="form.name" maxlength="160" placeholder="输入测试项目名称" /></label>
      <label class="v2-field">工程类别<el-input v-model="form.kind" maxlength="80" placeholder="如水库工程、河道治理工程" /></label>
      <label class="v2-field" v-if="!form.id">标段名称（每行一个，留空表示不分标段）<el-input v-model="form.names" type="textarea" :rows="3" placeholder="施工一标段" /></label>
      <label class="v2-field">项目说明<el-input v-model="form.description" maxlength="3000" type="textarea" /></label>
      <template #footer>
        <el-button @click="visible=false">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!form.name?.trim()" @click="save">{{ form.id?'保存修改':'创建项目' }}</el-button>
      </template>
    </el-dialog>
  </main>
</template>
<script setup>
import { computed, ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { editable } from '../../session'
import { read, send, useAction, date, confirmAction } from './shared'
import Steps from './Steps.vue'

const router = useRouter()
const { busy, run } = useAction()
const projects = ref([]), q = ref(''), visible = ref(false), form = ref({})
const filtered = computed(() => projects.value.filter(p =>
  [p.name,p.kind,...p.lots.map(l=>l.name)].join(' ').toLowerCase().includes(q.value.trim().toLowerCase())))
async function load() { projects.value = await read('projects') }
onMounted(() => run(load))
function edit(p) {
  form.value = p ? {id:p.id,name:p.name,kind:p.kind,description:p.description} : {name:'',kind:'',names:'',description:''}
  visible.value = true
}
function save() {
  run(async () => {
    const { id, names, ...body } = form.value
    if (id) await send('projects/'+id, body, 'put')
    else await send('projects', {...body, lots:names.split('\n').map(n=>n.trim()).filter(Boolean)})
    visible.value = false
    await load()
  })
}
async function remove(p) {
  if (await confirmAction('将一并删除全部标段、读标文件、策划成果和项目专属模板及其历史版本，无法恢复。','删除「'+p.name+'」？'))
    run(async () => { await send('projects/'+p.id, null, 'delete'); await load() })
}
</script>
