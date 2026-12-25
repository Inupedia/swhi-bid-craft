<template>
  <aside class="global-nav">
    <!-- 品牌 -->
    <div class="nav-brand">
      <img width="36" height="36" src="/water.svg" alt="">
      <div class="brand-text">
        <span class="brand-name">四川水发</span>
        <span class="brand-sub">对话式工程标书编制</span>
      </div>
    </div>

    <!-- 导航项 -->
    <nav class="nav-list">
      <router-link
        v-for="item in NAV"
        :key="item.path"
        :to="item.path"
        class="nav-item"
        :class="{ active: isActive(item.path) }"
      >
        <span class="nav-icon" v-html="item.icon" />
        <span class="nav-label">{{ item.label }}</span>
        <small v-if="item.path === '/home2'" class="trial">测试版</small>
      </router-link>
      <router-link v-if="user.role === 'admin'" to="/admin" class="nav-item" active-class="active">⚙　系统管理</router-link>
    </nav>

    <!-- 底部占位 -->
    <div class="nav-footer">
      <strong style="color:white;overflow-wrap:anywhere">{{ user.username }}</strong>
      <div class="nav-ver" style="margin:6px 0">{{ roles[user.role] }} · {{ user.can_ai ? 'AI 已授权' : '未开通 AI' }}</div>
      <el-button link style="color:#aac8ff" @click="dialog = true">修改密码</el-button>
      <el-button link style="color:#aac8ff" @click="logout">退出登录</el-button>
      <el-dialog v-model="dialog" title="修改密码" width="min(420px, 94vw)" append-to-body @closed="reset">
        <form @submit.prevent="changePassword" class="password-form">
          <el-input v-model="current" type="password" autocomplete="current-password" show-password placeholder="当前密码" />
          <el-input v-model="replacement" type="password" autocomplete="new-password" show-password placeholder="新密码，至少 8 个字符" />
          <el-input v-model="repeat" type="password" autocomplete="new-password" placeholder="再次输入新密码" />
          <el-button type="primary" native-type="submit" :loading="saving">保存新密码</el-button>
        </form>
      </el-dialog>
    </div>
  </aside>
</template>

<script setup>
import { user, roles, logout } from '../session'
import { useRoute } from 'vue-router'

import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import api from '../api'

const dialog = ref(false), saving = ref(false)
const current = ref(''), replacement = ref(''), repeat = ref('')
function reset() {
  current.value = replacement.value = repeat.value = ''
}
async function changePassword() {
  if (!current.value || replacement.value.length < 8 || replacement.value.length > 128)
    return ElMessage.warning('请填写当前密码，新密码须为 8–128 个字符')
  if (repeat.value !== replacement.value) return ElMessage.warning('两次新密码不一致')
  saving.value = true
  try {
    await api.post('/auth/password', { current: current.value, replacement: replacement.value })
    dialog.value = false
    ElMessage.success('密码已修改，其他设备需要重新登录')
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || '修改失败')
  } finally { saving.value = false }
}

const route = useRoute()

const NAV = [
  {
    path: '/',
    label: '首页',
    icon: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/></svg>',
  },
  {
    path: '/home2',
    label: '首页2',
    icon: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/></svg>',
  },
  {
    path: '/knowledge',
    label: '知识库',
    icon: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path d="M8 7h8M8 11h8M8 15h5"/></svg>',
  },
  {
    path: '/templates',
    label: '投标模板库',
    icon: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="4" y="3" width="16" height="18" rx="2"/><path d="M4 9h16M10 9v12M13 13h4m-4 4h3"/></svg>',
  },
  {
    path: '/experience',
    label: '经验库',
    icon: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l2.4 4.9 5.4.8-3.9 3.8.9 5.4-4.8-2.5-4.8 2.5.9-5.4L4.2 8.7l5.4-.8z"/></svg>',
  },
]

function isActive(path) {
  if (path === '/') return route.path === '/'
  if (path === '/home2' && route.name === 'workspace2') return true
  return route.path.startsWith(path)
}
</script>

<style scoped>
.password-form { display:grid; gap:14px }
.global-nav {
  width: 200px; flex-shrink: 0; height: 100%;
  background: var(--ink-900); border-right: 1px solid var(--ink-line);
  display: flex; flex-direction: column;
}

/* 品牌 */
.nav-brand { display: flex; align-items: center; gap: 10px; padding: 20px 16px 16px; border-bottom: 1px solid var(--ink-line); }
.brand-text { display: flex; flex-direction: column; min-width: 0; }
.brand-name { font-size: 17px; font-weight: 700; color: var(--ink-text); letter-spacing: 0.02em; white-space: nowrap; }
.brand-sub { font-size: 10px; color: var(--ink-text-3); margin-top: 1px; white-space: nowrap; }

/* 导航列表 */
.nav-list { flex: 1; padding: 12px 10px; display: flex; flex-direction: column; gap: 2px; }
.nav-item {
  display: flex; align-items: center; gap: 10px; padding: 9px 12px;
  border-radius: var(--radius-s); text-decoration: none; color: var(--ink-text-2);
  font-size: 13px; transition: all 0.15s ease-out;
}
.nav-item:hover { background: var(--ink-800); color: var(--ink-text); }
.nav-item.active { background: var(--brand); color: #fff; font-weight: 600; }
.nav-icon { display: flex; align-items: center; }
.trial { margin-left:auto; border:1px solid currentColor; border-radius:5px; padding:1px 5px; font-size:10px }
.nav-label { letter-spacing: 0.02em; }

.nav-footer { padding: 14px 16px; border-top: 1px solid var(--ink-line); }
.nav-ver { font-size: 10px; color: var(--ink-text-3); }
</style>
