import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import PipelineView from '@/views/PipelineView.vue'
import RedTideView from '@/views/RedTideView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/pipeline', name: 'pipeline', component: PipelineView },
    // 赤潮预警有区划归属/值班办理专属交互，固定路由须排在动态模块路由之前。
    { path: '/red_tide_alert', name: 'red-tide', component: RedTideView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
