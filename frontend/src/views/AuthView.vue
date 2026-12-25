<template>
  <main class="gate">
    <section class="identity">
      <div class="logo">四川水发</div>
      <h1>工程标书编制工作台</h1>
      <p>管理招标资料、编写章节，导出 Word 和 PDF 成果。</p>
      <svg viewBox="0 0 560 185" aria-hidden="true" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-linecap="round">
        <!-- 远山与库湾 -->
        <g opacity=".55">
          <path d="M4 89 56 60 81 72 128 34 150 51 165 43 214 78 244 63 265 76 321 38 362 71 389 58 447 95"/>
          <path d="m110 49 18-15 13 10m161 7 19-13 16 13"/>
          <circle cx="243" cy="35" r="14"/>
          <path d="M178 31h35m-18-6h10m61 19h30m-20-6h12"/>
        </g>
        <g stroke-width="1.45">
          <path d="M3 71 39 86 76 80 135 102H3m37 0 30 9H22m50-21 46-24 40 19 22-9 41 14h-52"/>
          <path d="M119 96H310m-44 0 60-28 44 15 40-40 54 36 24-9 69 31M410 43l14 27 25 17"/>
          <path d="M424 97l47-12 38 8 48-11m-110 37 52-15 58 12"/>
        </g>
        <!-- 静水、坝顶及泄水闸 -->
        <path d="M78 115h66m14-11h27m19 4h36m-114 15h43m-71 7h13m131-29h18m-65 18h15M9 122h32"/>
        <g stroke-width="1.7">
          <path d="M99 143 269 94l166 4 10 5-167-3-161 48z"/>
          <path d="m117 148 161-48 17 50-125 15m125-15h41m89 0h29l-9-47"/>
          <path d="m174 132 34 28m10-41 28 37m-1-45 23 42m33-53 13 50m8-49 10 49"/>
          <path d="M343 101v19l-13 34h81l12-34v-17m-80 9 80 1m-80 7 80 1"/>
          <path v-for="x in [349,367,385,403]" :key="x" :d="'M'+x+' 121v-14h13v14l-11 31h-13z'"/>
          <path d="M357 96V81h46v16m-49-16 6-5h41l5 5zM365 86h8v5h-8zm12 0h8v5h-8zm12 0h7v5h-7z"/>
          <path d="M3 132 49 120l46 10 45 24 51 14h59M557 137l-50-15-55 22-15 13h-20"/>
        </g>
        <path d="m352 127-7 20m24-18-6 17m25-20-7 21m25-21-7 19M321 159h50m-21 5h61m-121 5h46m60 4h37M3 178h554"/>
      </svg>
    </section>
    <form @submit.prevent="submit">
      <h2>{{ registering ? '创建账号' : '登录工作台' }}</h2>
      <label>用户名
        <el-input size="large" v-model.trim="username" placeholder="输入用户名" autocomplete="username" maxlength="40"/>
      </label>
      <label>密码
        <el-input size="large" type="password" show-password v-model="password" :autocomplete="registering ? 'new-password' : 'current-password'" :placeholder="registering ? '至少 8 个字符' : '输入密码'" maxlength="128"/>
      </label>
      <label v-if="registering">确认密码
        <el-input size="large" type="password" v-model="repeat" autocomplete="new-password" placeholder="再次输入密码"/>
      </label>
      <div role="alert">{{ error }}</div>
      <el-button type="primary" size="large" native-type="submit" :loading="busy">
        {{ registering ? '注册并进入' : '登录' }}
      </el-button>
      <button type="button" class="switch" @click="toggle">{{ registering ? '已有账号？返回登录' : '还没有账号？注册' }}</button>
    </form>
  </main>
</template>

<script setup>
import { ref } from 'vue'
import { signIn } from '../session'
const username = ref(''), password = ref(''), repeat = ref('')
const registering = ref(false), busy = ref(false), error = ref('')
function toggle() {
  registering.value = !registering.value
  error.value = password.value = repeat.value = ''
}
async function submit() {
  if (busy.value) return
  if (!/^[\p{L}\p{N}_.-]{2,40}$/u.test(username.value)) {
    error.value = '用户名需为 2–40 个字母、汉字、数字、点、下划线或短横线'
    return
  }
  if (!password.value) return error.value = '请输入密码'
  if (registering.value && password.value.length < 8) return error.value = '密码至少需要 8 个字符'
  if (registering.value && password.value !== repeat.value) return error.value = '两次密码不一致'
  busy.value = true
  try {
    await signIn(registering.value ? 'register' : 'login', { username: username.value, password: password.value })
  } catch (err) {
    const detail = err.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '无法登录，请检查账号或后端服务'
  } finally { busy.value = false }
}
</script>

<style scoped>
.gate { min-height:100%; display:flex; align-items:center; justify-content:center; gap:9vw; padding:36px; background:radial-gradient(ellipse at 20% 80%,#173967,transparent 70%),#0d192f; color:white }
.identity { width:min(43vw,540px) }
.logo { font-size:21px; font-weight:700; letter-spacing:.12em; margin-bottom:44px }
h1 { font-size:clamp(26px,3vw,42px); letter-spacing:1px }
p { color:#b7c8e1; margin:14px 0 34px; line-height:1.9 }
svg { color:#74a8ef; width:100%; opacity:.8 }
form { background:white; color:var(--text); padding:40px; width:min(100%,390px);flex-shrink:0; border-radius:18px; box-shadow:0 18px 72px #06112555 }
h2 { margin-bottom:26px; font-size:23px }
label { display:block; font-size:14px; margin-top:18px }
.el-input { margin-top:8px }
[role=alert] { color:var(--red); min-height:36px; padding:7px 0; font-size:13px }
.el-button,.switch { width:100% }
.switch { background:none;border:0;color:var(--brand);cursor:pointer;margin-top:22px }
@media(max-width:760px){.gate{flex-direction:column;gap:16px;padding:18px}.identity{width:min(100%,390px)}.logo{margin:0}.identity :is(h1,p){display:none}.identity svg{display:block;max-height:115px;margin-top:12px}form{padding:26px}}
</style>
