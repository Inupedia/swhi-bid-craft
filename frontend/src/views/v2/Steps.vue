<template>
  <div class="steps" aria-label="手动编制进度">
    <div v-for="(title,i) in stages" :key="title" :class="{current: i+1===stage, done:i+1<stage}">
      <b>{{ i+1 < stage ? '✓' : i+1 }}</b>{{ title }}
    </div>
  </div>
</template>
<script setup>
import { stages } from './shared'
defineProps({stage:Number})
</script>
<style scoped>
.steps { display:grid; grid-template-columns:repeat(6,1fr); gap:8px; color:#738098; font-size:13px }
.steps div { display:flex; align-items:center; gap:6px; white-space:nowrap }
.steps div:not(:last-child)::after { content:''; flex:1; background:var(--line); height:2px; margin-left:3px }
.steps b { border-radius:50%; background:#eef2f8; width:23px; text-align:center; line-height:23px; font-size:12px }
.steps .current { color:var(--brand); font-weight:600 }
.current b { color:white; background:var(--brand) }
.done b { color:#05734f; background:#d8f6ed }
@media(max-width:1100px) { .steps { grid-template-columns:repeat(3,1fr) } }
</style>
