import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import { moduleRoutes } from './generated/routes'
import App from './App.vue'
import '@cmvue/ui/styles.css'
import './styles.css'
createApp(App).use(createRouter({ history: createWebHistory(), routes: moduleRoutes })).mount('#app')
