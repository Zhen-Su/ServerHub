<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { CheckCircle2, CircleX, Clock3, LoaderCircle, ShieldCheck, Terminal } from 'lucide-vue-next'
import { api, apiRoot, countdown, readSsoError } from './api'

const profile = ref(null)
const input = ref(new URLSearchParams(location.search).get('code') || '')
const code = computed(() => input.value.replace(/[\s-]/g, '').toUpperCase())
const formatted = computed(() => code.value.slice(0, 4) + '-' + code.value.slice(4))
const valid = computed(() => /^[A-Z0-9]{8}$/.test(code.value))
const request = ref(null)
const error = ref('')
const step = ref('loading')
const busy = ref(false)
const now = ref(Date.now())
const remaining = computed(() => (Date.parse(request.value?.expires_at) - now.value) / 1000)
const expired = computed(() => !(remaining.value > 0))
let timer

async function start() {
  step.value = 'loading'
  try {
    profile.value = await api('/me')
    const expiredCode = new URLSearchParams(location.search).get('sso_error') === 'expired'
    error.value = readSsoError()
    if (!profile.value.sso_enabled) {
      step.value = 'disabled'
    } else if (expiredCode) {
      reset()
      error.value = '认证请求已过期，请在 SSH 客户端重新发起连接。'
    } else if (!input.value || !valid.value) {
      step.value = 'input'
      if (input.value) error.value = '请输入终端显示的 8 位授权码。'
    } else if (error.value) {
      step.value = 'login'
    } else {
      await lookup()
    }
  } catch (e) {
    error.value = e.message
    step.value = 'retry'
  }
}

async function lookup() {
  if (busy.value || !valid.value) return
  error.value = ''
  if (!profile.value.user?.sso) {
    step.value = 'login'
    return
  }
  await send()
}

async function send(action) {
  if (busy.value || (action && (step.value !== 'pending' || expired.value))) return
  busy.value = true
  error.value = ''
  try {
    const data = action
      ? await api('/ssh/approval', 'POST', { code: code.value, action })
      : await api('/ssh/approval?code=' + code.value)
    if (!['pending', 'approved', 'denied'].includes(data.status) || data.username !== profile.value.user.username) {
      throw Error('授权信息与当前账号不匹配。')
    }
    request.value = data
    step.value = data.status
    now.value = Date.now()
  } catch (e) {
    // Every request must complete SSO for its own code, even if the dashboard is open.
    request.value = null
    step.value = e.status === 401 ? 'login' : 'input'
    if (e.status !== 401) error.value = e.message
  } finally {
    busy.value = false
  }
}

function reset() {
  step.value = 'input'
  input.value = ''
  error.value = ''
  request.value = null
  window.history.replaceState(null, '', '/ssh')
}
onMounted(() => {
  document.title = 'SSH 连接授权 · ServerHub'
  start()
  timer = setInterval(() => { now.value = Date.now() }, 1000)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <main class="sign-in">
    <section class="approval">
      <div class="brand"><img src="/logo.svg" alt="" />ServerHub</div>
      <div class="request-title">
        <Terminal />
        <h1>SSH 连接授权</h1>
        <span v-if="profile?.sso_mock" class="badge">本机模拟</span>
      </div>
      <p v-if="step === 'loading'" role="status"><LoaderCircle class="spin" /> 正在查询连接请求…</p>
      <p v-else-if="step === 'disabled'">当前工作台未开启 SSO 登录。</p>
      <form v-else-if="step === 'input'" @submit.prevent="lookup">
        <label for="code">请输入 SSH 客户端显示的 8 位授权码</label>
        <div class="control">
          <input id="code" class="code" v-model="input" spellcheck="false" maxlength="16"
            placeholder="XXXX-XXXX" autocomplete="one-time-code" autocapitalize="characters" required />
        </div>
        <button class="btn primary" :disabled="!valid || busy">
          <LoaderCircle v-if="busy" class="spin" />查看连接请求
        </button>
      </form>
      <template v-else-if="step === 'login'">
        <p>请使用发起 SSH 连接的账号完成统一认证，随后核对连接信息。</p>
        <div class="code challenge">{{ formatted }}</div>
        <a class="btn primary" :href="apiRoot + '/sso/start?code=' + code">
          <ShieldCheck />{{ profile.sso_mock ? '模拟 SSO 登录' : '公司 SSO 登录' }}
        </a>
      </template>
      <template v-else-if="step === 'pending'">
        <div class="challenge code">{{ formatted }}</div>
        <dl>
          <dt>连接账号</dt><dd>{{ request.name }}（{{ request.username }}）</dd>
          <dt>目标服务器</dt><dd>{{ request.asset_name }} · {{ request.ip }}</dd>
          <dt>请求来源</dt><dd class="code">{{ request.source_ip || '未知' }}</dd>
        </dl>
        <p v-if="expired" class="danger-text" role="alert">授权码已过期，请在 SSH 客户端重新发起连接。</p>
        <template v-else>
          <p class="warning notice">请核对终端中的授权码和目标服务器。若非本人发起，请拒绝。</p>
          <p class="time"><Clock3 />剩余 {{ countdown(remaining) }}</p>
          <div class="buttons">
            <button class="btn" :disabled="busy" @click="send('deny')">拒绝</button>
            <button class="btn primary" :disabled="busy" @click="send('approve')">
              <LoaderCircle v-if="busy" class="spin" />确认连接
            </button>
          </div>
        </template>
      </template>
      <p v-else-if="step === 'approved'" class="approved" role="status">
        <CheckCircle2 />已授权，请返回 SSH 客户端按回车继续连接。
      </p>
      <p v-else-if="step === 'denied'" role="status"><CircleX />已拒绝此次连接。</p>
      <p v-if="error" role="alert" class="danger-text">{{ error }}</p>
      <footer>
        <button class="link" v-if="step === 'retry'" @click="start">重试</button>
        <button v-else-if="!['input', 'disabled', 'loading'].includes(step)" class="link" :disabled="busy"
          @click="reset">输入其他授权码</button>
        <a href="/" class="link">返回工作台</a>
      </footer>
    </section>
  </main>
</template>

<style scoped>
.approval {
  background: white;
  width: min(462px, 100%);
  border-radius: 20px;
  padding: clamp(22px, 5vw, 38px);
  box-shadow: 0 20px 60px #334f9817;
  overflow-wrap: anywhere;
  line-height: 1.6;
}
.request-title, p, .buttons, footer {
  display: flex;
  align-items: center;
  gap: 9px;
}
.request-title {
  margin: 24px 0 16px;
  flex-wrap: wrap;
}
h1 { font-size: 21px; }
.request-title svg { color: var(--blue); width: 22px; height: 22px; }
.badge { background: var(--soft); color: var(--blue); }
.control, p, .buttons { margin-top: 12px; }
.challenge, input {
  font-size: 22px;
  text-align: center;
  letter-spacing: .08em;
  text-transform: uppercase;
  font-weight: 600;
}
.challenge {
  margin: 18px 0;
  padding: 11px;
  background: var(--soft);
  color: var(--blue);
  border-radius: 10px;
}
.btn { width: 100%; min-height: 42px; }
form .btn { margin-top: 17px; }
dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 6px 14px;
}
dt, .time { color: var(--light); }
dd { margin: 0; color: var(--ink); }
.approved { color: #087d5f; }
footer { justify-content: space-between; margin-top: 20px; }
</style>
