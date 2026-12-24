<script setup>
import { computed, ref, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { X, LoaderCircle, Terminal as Shell, ExternalLink } from 'lucide-vue-next'
import { connectionPasswordLabel, hostBlock } from './api'
import '@xterm/xterm/css/xterm.css'

const props = defineProps({ item: Object, currentAsset: Object, now: Number, user: Object, account: String })
const emit = defineEmits(['close'])
const hostMessage = computed(() => hostBlock(props.currentAsset, props.now))
const shared = !props.item.lease
const dialog = ref(),
  screen = ref(),
  password = ref(''),
  stage = ref('idle'),
  error = ref('')
const states = { idle: '待连接', connecting: '连接中', online: '已连接', closed: '已断开' }
watch(
  () => connectionPasswordLabel(props.user),
  () => {
    if (stage.value !== 'connecting') password.value = ''
  },
)
let term, fit, socket, resize
function send(packet) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(packet))
}
function dimensions() {
  return { cols: Math.min(1000, term.cols), rows: Math.min(500, term.rows) }
}
function connect() {
  if (hostMessage.value || !password.value || stage.value === 'connecting' || stage.value === 'online') return
  error.value = ''
  stage.value = 'connecting'
  term.reset()
  fit.fit()
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  const ws = new WebSocket(
    protocol +
      '//' +
      location.host +
      '/api/terminal/' +
      encodeURIComponent(props.item.access_id || props.item.lease.id),
  )
  socket = ws
  ws.onopen = () => {
    if (ws !== socket) return ws.close()
    send({ type: 'auth', password: password.value, ...dimensions() })
    password.value = ''
  }
  ws.onmessage = async (event) => {
    if (socket !== ws) return
    const msg = JSON.parse(event.data)
    if (msg.type === 'output') term.write(msg.data)
    if (msg.type === 'error') error.value = msg.message
    if (msg.type === 'ready') {
      stage.value = 'online'
      await nextTick()
      fit.fit()
      term.focus()
    }
  }
  ws.onclose = () => {
    if (ws !== socket) return
    password.value = ''
    if (!error.value)
      error.value =
        stage.value === 'online'
          ? '终端已断开。若授权仍有效，可以重新连接。'
          : '连接未建立，请检查登录状态和服务器的使用状态。'
    stage.value = 'closed'
    socket = null
  }
}
onMounted(() => {
  dialog.value.showModal()
  term = new Terminal({
    fontFamily: 'Consolas, monospace',
    fontSize: 15,
    cursorBlink: true,
    scrollback: 3000,
    theme: {
      background: '#10192b',
      foreground: '#e5ecfa',
      cursor: '#92ceff',
      selectionBackground: '#315695',
    },
  })
  fit = new FitAddon()
  term.loadAddon(fit)
  term.open(screen.value)
  term.onData((data) => {
    if (stage.value !== 'online') return
    for (let i = 0; i < data.length; i += 8192) send({ type: 'input', data: data.slice(i, i + 8192) })
  })
  term.onResize(() => {
    if (stage.value === 'online') send({ type: 'resize', ...dimensions() })
  })
  resize = new ResizeObserver(() => fit.fit())
  resize.observe(screen.value)
})
onBeforeUnmount(() => {
  resize?.disconnect()
  const previous = socket
  socket = null
  previous?.close()
  password.value = ''
  term?.dispose()
})
</script>
<template>
  <dialog ref="dialog" class="shell" aria-label="内置终端" @cancel.prevent>
    <header>
      <Shell /><strong>{{ item.name }}</strong
      ><span class="shell-status" :class="{ online: stage === 'online' }">{{ states[stage] }}</span>
      <button
        class="icon push"
        aria-label="关闭终端"
        :title="shared ? '关闭终端，断开共享连接' : '关闭终端，保留独占'"
        @click="emit('close')"
      >
        <X />
      </button>
    </header>
    <div ref="screen" class="screen"></div>
    <div class="auth-box" v-if="stage !== 'online'">
      <form @submit.prevent="connect">
        <h2>{{ account }}@{{ item.name }}</h2>
        <p>
          当前 ServerHub 账号为 <b>{{ user.username }}</b>
        </p>
        <label class="label" for="gateway-password">{{ connectionPasswordLabel(user) }}</label>
        <input
          id="gateway-password"
          type="password"
          v-model="password"
          required
          maxlength="128"
          autofocus
          autocomplete="off"
          :disabled="!!hostMessage || stage === 'connecting'"
        />
        <p v-if="user.password_sync_pending" class="fine">
          重新登录 ServerHub 即可同步密码，之后连接服务器也使用登录密码。
        </p>
        <p v-else-if="user.jms_mode === 'linked'" class="fine">个人连接密码与 ServerHub 登录密码分开管理。</p>
        <p v-if="hostMessage" class="shell-error" role="status">{{ hostMessage }}</p>
        <p v-else-if="error" class="shell-error" role="alert">{{ error }}</p>
        <button class="btn primary" :disabled="!!hostMessage || stage === 'connecting'">
          <LoaderCircle v-if="stage === 'connecting'" class="spin" />{{
            stage === 'connecting' ? '正在连接…' : '连接服务器'
          }}
        </button>
        <a v-if="!hostMessage && item.connect_url" :href="item.connect_url" target="_blank" rel="noopener noreferrer"
          >需要多因素认证？打开网页终端 <ExternalLink
        /></a>
        <p
          v-if="!hostMessage && item.connect_url && user.connection_username && user.connection_username !== user.username"
          class="fine"
        >
          网页终端请使用 <b>{{ user.connection_username }}</b> 和 {{ connectionPasswordLabel(user) }} 登录。
        </p>
      </form>
    </div>
    <div class="shell-foot">
      SSH · {{ item.ip }}
      <span>{{ shared ? '共享连接 · 关闭终端后断开' : '关闭终端会断开连接，保留独占时间' }}</span>
    </div>
  </dialog>
</template>
<style scoped>
.shell {
  width: min(1150px, 96vw);
  height: min(780px, 92dvh);
  background: #10192b;
  color: #edf3ff;
  overflow: hidden;
  border: 1px solid #34435a;
}
.shell[open] {
  display: flex;
  flex-direction: column;
}
.shell header {
  padding: 11px 18px;
  gap: 12px;
  background: #1b2942;
  justify-content: flex-start;
}
.shell header strong {
  color: #f4f8ff;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.shell header .icon {
  color: white;
}
.shell header .icon:hover {
  background: #34435a;
}
.shell-status {
  font-size: 12px;
  color: #bfcee6;
  white-space: nowrap;
}
.shell-status.online {
  color: #43dbb5;
}
.screen {
  flex: 1;
  min-height: 0;
  padding: 10px;
}
.auth-box {
  position: absolute;
  inset: 56px 0 36px;
  background: #10192b;
  display: grid;
  place-items: center;
  overflow: auto;
  padding: 12px;
}
.auth-box form {
  background: #1b2942;
  border: 1px solid #35425e;
  border-radius: 16px;
  padding: 26px;
  width: min(380px, 100%);
  overflow-wrap: anywhere;
}
.auth-box h2 {
  font:
    600 18px Consolas,
    monospace;
  color: white;
  margin: 0 0 12px;
}
.auth-box p,
.auth-box label {
  color: #ccd9ef;
  font-size: 13px;
}
.auth-box b {
  color: #f4f8ff;
}
.auth-box input {
  background: #10192b;
  color: #eef2ff;
  border-color: #435777;
}
.auth-box .btn {
  width: 100%;
  margin: 20px 0 16px;
}
.auth-box a {
  font-size: 12px;
  color: #aec9ff;
}
.auth-box a svg {
  width: 13px;
  height: 13px;
  vertical-align: middle;
}
.auth-box .shell-error {
  color: #ffb4aa;
  line-height: 1.5;
}
.shell-foot {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
  padding: 10px 16px;
  color: #bccae2;
  background: #1b2942;
}
@media (max-width: 600px) {
  .shell-foot span {
    display: none;
  }
}
</style>
