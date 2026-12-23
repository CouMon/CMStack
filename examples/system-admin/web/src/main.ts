import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import { moduleRoutes } from './generated/routes'
import App from './App.vue'
import '@cmvue/ui/theme.css'
import '@cmvue/ui/layout.css'
import '@cmvue/ui/feedback.css'
import '@cmvue/ui/styles.css'
import './styles.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/dashboard' },
    { path: '/dashboard', name: 'dashboard', component: () => import('./Dashboard.vue') },
    ...moduleRoutes,
  ],
})

createApp(App).use(router).mount('#app')
