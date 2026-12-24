<script setup>
import { computed, ref, watch } from 'vue'
import { ArrowUpRight, Clock3, Copy, Info, LoaderCircle, Monitor, Terminal } from 'lucide-vue-next'
import { api, stamp, canShare, hostBlock, connectionPasswordLabel } from './api'

const props = defineProps({ item: Object, currentAsset: Object, user: Object, options: Object, now: Number })
const emit = defineEmits(['close', 'next', 'refresh', 'copy'])
const shared = !props.item.lease
const access = ref(null)
const connection = computed(() => (shared ? { ...props.item, ...access.value } : props.currentAsset))
const useClient = ref(false)
const client = computed(() => connection.value.ssh_client)
const clientFields = [
  ['host', '主机'],
  ['port', '端口'],
  ['username', '用户名'],
]
const passwordSource = computed(() => connectionPasswordLabel(props.user))
const preparing = ref(false)
const error = ref('')
const hostMessage = computed(() => hostBlock(props.currentAsset, props.now))
const blocked = computed(() => {
  if (hostMessage.value) return hostMessage.value
  const a = props.currentAsset
  if (a.lease && a.lease.user_id !== props.user.id) return `${a.lease.user_name} 正在独占，请稍后再连接。`
  if (!shared && a.lease?.id === props.item.lease.id && a.status === 'busy') return ''
  if (!shared) return '本次独占已结束或正在交接，请返回查看最新状态。'
  if (a.queue.length) return '已有成员等待独占，暂停新共享连接。'
  return canShare(a) ? '' : '服务器状态已变化，请返回查看最新状态。'
})
// Shared grants renew on the server. Their initial expiry does not limit saved SSH settings.
const expired = computed(() => !shared && Date.parse(props.currentAsset.lease?.expires_at) <= props.now)
let request = 0
watch(
  blocked,
  (reason) => {
    if (!shared) return
    if (!reason) return prepare()
    request++
    access.value = null
    preparing.value = false
    error.value = ''
  },
  { immediate: true },
)

async function prepare() {
  if (blocked.value) return
  const seq = ++request
  preparing.value = true
  error.value = ''
  try {
    const result = await api('/assets/' + props.item.id + '/connect', 'POST', {})
    if (!result?.access_id) throw Error('未获取到连接信息，请重试')
    if (seq === request) access.value = result
  } catch (e) {
    if (seq === request) error.value = e.message
  } finally {
    if (seq === request) preparing.value = false
    emit('refresh')
  }
}
</script>

<template>
  <div>
    <div v-if="blocked" class="notice warning" role="alert"><Info />{{ blocked }}</div>
    <div v-else-if="preparing" class="notice" role="status">
      <LoaderCircle class="spin" />正在确认连接权限…
    </div>
    <div v-else-if="error" class="notice warning" role="alert"><Info />{{ error }}</div>
    <div v-else-if="expired" class="notice warning">
      <Clock3 />本次独占已到期，请返回查看最新状态。
    </div>
    <template v-else>
      <div v-if="connection.ssh_command">
        <div v-if="client" class="choice" role="group" aria-label="本地连接方式">
          <button :aria-pressed="!useClient" @click="useClient = false">
            <Terminal />SSH 命令
          </button>
          <button :aria-pressed="useClient" @click="useClient = true">
            <Monitor />SSH 客户端
          </button>
        </div>
        <template v-if="useClient && client">
          <p class="sub client-hint">在 Xshell 等工具中新建 SSH 会话，填写下方的主机和端口，完整复制用户名。</p>
          <dl class="ssh-client">
            <div v-for="[key, label] in clientFields" :key="key">
              <dt>{{ label }}</dt>
              <dd>
                <code class="code">{{ client[key] }}</code>
                <button
                  class="icon"
                  :aria-label="'复制' + label"
                  @click="emit('copy', String(client[key]), label)"
                >
                  <Copy />
                </button>
              </dd>
            </div>
            <div>
              <dt>密码</dt>
              <dd>在客户端输入 {{ passwordSource }}</dd>
            </div>
          </dl>
        </template>
        <template v-else>
          <div class="ssh-command">
            <code class="code" id="ssh-command">{{ connection.ssh_command }}</code>
            <button
              class="icon"
              aria-label="复制 SSH 命令"
              @click="emit('copy', connection.ssh_command, 'SSH 命令')"
            >
              <Copy />
            </button>
          </div>
          <p class="sub fine">请按提示输入 <strong>{{ passwordSource }}</strong>。</p>
        </template>
        <p class="sub fine ssh-identity">
          <template v-if="user.connection_username && user.connection_username !== user.username">
            SSH 连接账号为 <strong>{{ user.connection_username }}</strong>，请保留完整用户名。
          </template>
          <template v-if="user.password_sync_pending">连接密码待同步。</template>
          <template v-else>登录密码和连接密码{{ user.jms_mode === 'managed' ? '同步更新' : '分开管理' }}。</template>
          系统会自动代填服务器的 <strong>{{ options.account }}</strong> 密码。
        </p>
      </div>
      <p class="desc" v-else-if="options.terminal">
        输入 <strong>{{ passwordSource }}</strong> 验证身份，连接后使用
        <strong>{{ options.account }}</strong> 账号。
      </p>
      <p v-if="!options.terminal && connection.connect_url" :class="connection.ssh_command ? 'sub fine' : 'desc'">
        登录网页终端时，<template v-if="user.connection_username">
          用户名填写 <strong>{{ user.connection_username }}</strong>，
        </template>密码填写 {{ passwordSource }}。
      </p>
      <p v-if="user.password_sync_pending" class="sub fine">
        重新登录 ServerHub 即可同步密码，之后连接服务器也使用登录密码。
      </p>
      <div v-if="shared" class="notice">
        <Info />
        <span v-if="connection.ssh_command">共享时可直接使用 SSH 命令或保存的 Xshell 会话，无需先登录 ServerHub。</span>
        <span v-else>共享时可直接连接，使用结束后请断开连接。</span>
      </div>
      <div v-else class="notice">
        <Clock3 />独占将在 {{ stamp(currentAsset.lease.expires_at) }} 到期，请提前保存工作。
      </div>
    </template>
    <footer>
      <button class="btn" @click="emit('close')">关闭</button>
      <button v-if="hostMessage && options.terminal" class="btn primary" disabled>
        <Terminal />打开内置终端
      </button>
      <button v-else-if="hostMessage" class="btn primary" disabled>
        <Terminal />打开网页终端<ArrowUpRight />
      </button>
      <template v-else-if="!blocked && !preparing">
        <button v-if="shared && error" class="btn primary" @click="prepare">重试</button>
        <template v-else-if="!expired">
          <button v-if="options.terminal" class="btn primary" @click="emit('next', 'terminal', connection)">
            <Terminal />打开内置终端
          </button>
          <a
            class="btn primary"
            v-else-if="connection.connect_url"
            :href="connection.connect_url"
            target="_blank"
            rel="noopener noreferrer"
            @click="emit('close')"
            ><Terminal />打开网页终端<ArrowUpRight
          /></a>
        </template>
      </template>
    </footer>
  </div>
</template>
