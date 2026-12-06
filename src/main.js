import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import Antd from 'ant-design-vue'
import 'ant-design-vue/dist/reset.css'
import './styles/tech-theme.less'
import './styles/silver-command.less'
import pinia from './stores'
import './api'
const app = createApp(App)

app.use(router)
app.use(Antd)
app.use(pinia)
app.mount('#app')
