import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import { moduleRoutes } from './generated/routes'
import '@cmvue/ui/styles.css'
import './generated/tokens.css'
import './styles.css'
const router = createRouter({
  history: createWebHistory(),
  routes: moduleRoutes,
})
createApp(App).use(router).mount('#app')
