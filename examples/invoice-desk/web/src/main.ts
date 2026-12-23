import { createApp } from 'vue'
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { moduleRoutes } from './generated/routes'
import App from './App.vue'
import '@cmvue/ui/styles.css'
import '@cmvue/ui/theme.css'
import '@cmvue/ui/layout.css'
import '@cmvue/ui/feedback.css'
import './styles.css'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/dashboard' },
  {
    path: '/dashboard',
    name: 'dashboard',
    component: () => import('./modules/invoices/DashboardView.vue'),
    meta: { title: 'Overview', description: 'A current-page summary from the invoice API.' },
  },
  ...moduleRoutes,
  {
    path: '/invoices/:record_id/edit',
    name: 'invoice-edit',
    redirect: to => ({
      name: 'invoices',
      query: { edit: String(to.params.record_id) },
    }),
  },
  {
    path: '/invoices/:record_id',
    name: 'invoice-detail',
    component: () => import('./modules/invoices/InvoiceDetailView.vue'),
    meta: { title: 'Invoice details', permission: 'invoices.read' },
  },
  { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
]

const router = createRouter({ history: createWebHistory(), routes })
createApp(App).use(router).mount('#app')
