<template>
  <main class="admin">
    <h1>系统管理</h1>
    <a href="/api/v2/skill-center" target="_blank" rel="noopener">打开首页2后台技能中心 ↗</a>
    <p>仅管理员可见。每个账号拥有独立的项目、文件、知识库和经验库。</p>
    <section>
      <h2>DeepSeek 模型</h2>
      <p>用于对话、资料提炼和标书编制。配置更新后对所有已授权账号生效。</p>
      <div class="settings">
        <el-select v-model="model.model" style="width:210px" aria-label="模型">
          <el-option label="DeepSeek Flash" value="deepseek-flash"/>
          <el-option label="DeepSeek V4 Pro" value="deepseek-v4-pro"/>
        </el-select>
        <el-input v-model="key" type="password" autocomplete="new-password" style="width:300px"
          :placeholder="model.configured ? '已配置密钥，留空保持不变' : '填写 DeepSeek API Key'"/>
        <el-button type="primary" @click="saveModel" :loading="busy">保存配置</el-button>
      </div>
    </section>
    <section>
      <h2>用户与权限</h2>
      <p>编辑者可管理自己的项目，只读用户可查看已有资料。修改权限会注销该用户的现有会话。</p>
      <el-table :data="users" row-key="id">
        <el-table-column label="用户名" prop="username" min-width="140"/>
        <el-table-column label="角色" width="160">
          <template #default="{ row }">
            <el-select v-model="row.role" :disabled="row.id===user.id" @change="role => { if (role==='viewer') row.can_ai=false }">
              <el-option v-for="(label, value) in roles" :key="value" :label="label" :value="value"/>
            </el-select>
          </template>
        </el-table-column>
        <el-table-column v-for="(label, prop) in switches" :key="prop" :label="label" width="116">
          <template #default="{ row }">
            <el-switch v-model="row[prop]" :aria-label="label" :disabled="row.id===user.id || (prop==='can_ai' && row.role==='viewer')"/>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <span v-if="row.id===user.id">当前账号</span>
            <el-button v-else type="primary" plain size="small" @click="saveUser(row)">保存</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </main>
</template>
<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { user, roles } from '../session'
import { api } from '../api'
const users = ref([]), model = ref({}), key = ref(''), busy = ref(false)
const switches = { enabled:'账号启用', can_ai:'AI 与解析', can_export:'导出成果' }
onMounted(async () => {
  users.value = (await api.get('/admin/users')).data
  model.value = (await api.get('/admin/model')).data
})
async function saveModel() {
  busy.value = true
  try {
    model.value = (await api.put('/admin/model', { model:model.value.model, api_key:key.value || null })).data
    ElMessage.success('模型配置已更新')
  } catch (e) { ElMessage.error(e.response?.data?.detail || '保存失败') }
  finally { key.value = ''; busy.value = false }
}
async function saveUser(row) {
  const { role, enabled, can_ai, can_export } = row
  try {
    Object.assign(row, (await api.patch('/admin/users/'+row.id, { role, enabled, can_ai, can_export })).data)
    ElMessage.success('用户权限已更新')
  } catch { ElMessage.error('保存失败，请刷新后重试') }
}
</script>
<style scoped>
.admin { max-width:1210px; margin:auto; padding:36px; color:var(--text) }
h1 { font-size:24px } h2 { font-size:17px }
p { color:var(--text-2); line-height:1.8; font-size:14px; margin:8px 0 20px }
section { background:white; border:1px solid var(--line); border-radius:12px; padding:24px; margin-top:22px }
.settings { display:flex; align-items:center; flex-wrap:wrap; gap:14px }
</style>
