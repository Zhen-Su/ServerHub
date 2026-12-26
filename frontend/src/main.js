import { createApp, defineAsyncComponent } from 'vue'
import App from './App.vue'
import './style.css'

const SshApproval = defineAsyncComponent(() => import('./SshApproval.vue'))
createApp(/^\/ssh\/?$/.test(location.pathname) ? SshApproval : App).mount('#app')
