<template>
  <AuthView v-if="ready && !user" />
  <div v-else-if="user" class="app-shell">
    <GlobalNav v-if="!isFullscreen" />
    <div class="app-main" :class="{ fullscreen: isFullscreen }">
      <el-empty v-if="route.name === 'admin' && user.role !== 'admin'" description="仅管理员可访问" />
      <router-view v-else :key="route.path" />
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import GlobalNav from './components/GlobalNav.vue'

import AuthView from './views/AuthView.vue'
import { user, ready, restore } from './session'
restore()
const route = useRoute()
const isFullscreen = computed(() => !!route.meta.fullscreen)
</script>

<style scoped>
.app-shell { display: flex; height: 100%; width: 100%; }
.app-main { flex: 1; min-width: 0; height: 100%; overflow: auto; }
.app-main.fullscreen { overflow: hidden; }
</style>
