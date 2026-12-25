import { computed, ref } from 'vue'
import axios from 'axios'

export const user = ref(null)
export const editable = computed(() => user.value?.role !== 'viewer')
export const roles = { admin: '管理员', editor: '编辑者', viewer: '只读用户' }
export const ready = ref(false)
const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('bidcraft-auth') : null
if (channel) channel.onmessage = () => location.replace('/')

export async function restore() {
  try {
    user.value = (await axios.get('/api/auth/me')).data
  } catch {
    user.value = null
  } finally {
    ready.value = true
  }
}

export async function signIn(mode, body) {
  const result = await axios.post('/api/auth/' + mode, body)
  user.value = result.data
  channel?.postMessage('change')
}

export async function logout() {
  await axios.post('/api/auth/logout')
  channel?.postMessage('change')
  location.replace('/')
}
