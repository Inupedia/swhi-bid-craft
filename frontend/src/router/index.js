import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/home2', name: 'home2', component: () => import('../views/v2/Home.vue') },
    { path: '/workspace2/:id', name: 'workspace2', component: () => import('../views/v2/Workspace.vue') },
    { path: '/templates', name: 'templates', component: () => import('../views/v2/Templates.vue') },
    { path: '/templates/:id', name: 'template-editor', component: () => import('../views/v2/TemplateEditor.vue') },
    { path: '/admin', name: 'admin', component: () => import('../views/AdminView.vue') },
    {
      path: '/',
      name: 'home',
      component: () => import('../views/HomeView.vue'),
    },
    {
      path: '/workspace/:projectId',
      name: 'workspace',
      component: () => import('../views/WorkspaceView.vue'),
      props: true,
      meta: { fullscreen: true },
    },
    {
      path: '/knowledge',
      name: 'knowledge',
      component: () => import('../views/KnowledgeView.vue'),
    },
    {
      path: '/knowledge/pages',
      name: 'knowledge-pages',
      component: () => import('../views/KnowledgePagesView.vue'),
    },
    {
      path: '/knowledge/methods',
      name: 'knowledge-methods',
      component: () => import('../views/MethodEntriesView.vue'),
    },
    {
      path: '/experience',
      name: 'experience',
      component: () => import('../views/ExperienceView.vue'),
    },
  ],
})

export default router
