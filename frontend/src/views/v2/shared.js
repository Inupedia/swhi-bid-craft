import { ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../../api'
import './v2.css'

export const categories = { company: '企业标准模板', owner: '招标人指定模板', sample: '历史优秀标书模板', section: '专项章节模板' }
export const modes = { fixed: '固定原文', variable: '事实变量', ai: 'AI 编写', manual: '人工填写' }
export const stages = ['智能读标', '编制策划', '资料核验', '分章编写', '响应审查', '初稿导出']
export const stageNotes = [
  '核对招标文件、补遗、标段范围和工程事实，整理评分要求。',
  '选择适用模板，核对目录与招标人指定格式，分配评分项。',
  '逐章核验编写依据、变量来源及缺件。',
  '确认章节思路，编写正文，核对固定条款与待填项。',
  '复查评分覆盖、工期承诺和历史项目残留。',
  '核对成果版本、版式和导出权限。'
]
export const date = value => new Date(value).toLocaleDateString('zh-CN')
export const read = async path => (await api.get('/v2/' + path)).data
export const send = async (path, data, method='post') =>
  (await api.request({ url:'/v2/' + path, method, data, timeout:120000 })).data

export const confirmAction = (msg, title) => ElMessageBox.confirm(msg, title, {
  confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning'
}).then(() => true, () => false)

export function useAction() {
  const busy = ref(false)
  async function run(fn) {
    if (busy.value) return
    busy.value = true
    try { await fn() } catch (err) {
      const detail = err.response?.data?.detail
      if (err.response?.status !== 403)
        ElMessage.error(typeof detail === 'string' ? detail : detail?.[0]?.msg || '请求失败，请检查服务是否可用')
    } finally { busy.value = false }
  }
  return { busy, run }
}
