import { createApp } from 'vue'
import App from './App.vue'
import FeatureApp from './FeatureApp.vue'

createApp(window.location.pathname === '/features' ? FeatureApp : App).mount('#app')
