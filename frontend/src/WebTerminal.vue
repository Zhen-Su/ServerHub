<script setup>
import { computed, ref, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { X, LoaderCircle, Terminal as Shell } from 'lucide-vue-next'
import { api, hostBlock } from './api'
import { openTerminal } from './terminal'
import '@xterm/xterm/css/xterm.css'

const props = defineProps({ item: Object, currentAsset: Object, now: Number, user: Object, account: String, expired: Boolean, resume: Boolean })
const emit = defineEmits(['close'])
const hostMessage = computed(() => hostBlock(props.currentAsset, props.now))
const shared = !props.item.lease
const dialog = ref(), screen = ref(), stage = ref('idle'), error = ref('')
const states = { idle: '待连接', connecting: '连接中', online: '已连接', closed: '已断开' }
let term, fit, transport, resize, disposed = false, resume = props.resume

function disconnected(message) {
  if (disposed) return
  error.value = message || (stage.value === 'online'
    ? '终端已断开。若授权仍有效，可以重新连接。'
    : '连接未建立，请检查登录状态和服务器的使用状态。')
  stage.value = 'closed'
  transport = null
}

async function connect() {
  if (props.expired || hostMessage.value || stage.value === 'connecting' || stage.value === 'online') return
  error.value = ''
  stage.value = 'connecting'
  term.reset()
  fit.fit()
  try {
    const data = resume ? { resume: true } : {}
    resume = false
    const credentials = await api('/assets/' + props.item.id + '/terminal', 'POST', data)
    if (disposed || props.expired) return
    if (credentials.sso_url) {
      location.assign(credentials.sso_url)
      return
    }
    transport = openTerminal(credentials, {
      dimensions: () => ({ cols: Math.min(1000, term.cols), rows: Math.min(500, term.rows) }),
      output: (bytes) => term.write(bytes),
      ready() {
        stage.value = 'online'
        nextTick(() => {
          if (disposed || !transport) return
          fit.fit()
          transport.resize()
          term.focus()
        })
      },
      disconnected,
    })
  } catch (e) {
    disconnected(e.status ? e.message : '建立终端连接失败，请重试。')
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
  term.onData((data) => transport?.input(data))
  term.onBinary((data) => transport?.input(Uint8Array.from(data, (char) => char.charCodeAt(0))))
  term.onResize(() => transport?.resize())
  resize = new ResizeObserver(() => fit.fit())
  resize.observe(screen.value)
  connect()
})
onBeforeUnmount(() => {
  disposed = true
  resize?.disconnect()
  transport?.close()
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
        <p v-if="expired" class="shell-error" role="status">网页登录已失效，请关闭终端并重新登录。</p>
        <p v-else-if="hostMessage" class="shell-error" role="status">{{ hostMessage }}</p>
        <p v-else-if="error" class="shell-error" role="alert">{{ error }}</p>
        <button v-if="expired" type="button" class="btn primary" @click="emit('close')">返回登录</button>
        <button v-else class="btn primary" :disabled="!!hostMessage || stage === 'connecting'">
          <LoaderCircle v-if="stage === 'connecting'" class="spin" />{{
            stage === 'connecting' ? '正在连接…' : '重新连接'
          }}
        </button>
      </form>
    </div>
    <div class="shell-foot">
      <template v-if="expired">网页登录已失效，重新连接前请先登录。</template>
      <template v-else>
        SSH · {{ item.ip }}
        <span>{{ shared ? '共享连接 · 关闭终端后断开' : '关闭终端会断开连接，保留独占时间' }}</span>
      </template>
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
.auth-box p {
  color: #ccd9ef;
  font-size: 13px;
}
.auth-box b {
  color: #f4f8ff;
}
.auth-box .btn {
  width: 100%;
  margin: 20px 0 16px;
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
