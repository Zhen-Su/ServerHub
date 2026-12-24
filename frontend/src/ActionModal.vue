<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { Clock3, Server, TriangleAlert, Info, LoaderCircle, Copy, RefreshCw } from 'lucide-vue-next'
import Dialog from './Dialog.vue'
import SessionList from './SessionList.vue'
import HostHealth from './HostHealth.vue'
import ConnectionPanel from './ConnectionPanel.vue'
import { api, stamp, duration, states, assetState, canShare, hostBlock } from './api'
const props = defineProps({
  kind: String,
  item: Object,
  currentAsset: Object,
  user: Object,
  now: Number,
  options: Object,
})
const emit = defineEmits(['close', 'done', 'next', 'refresh'])
const kind = props.kind
// Show the latest state, but keep each action tied to the object the user chose.
const original = props.item
const item = computed(() => props.currentAsset ?? original)
const booking = kind === 'claim' || kind === 'queue'
const hostMessage = computed(() =>
  ['details', 'claim', 'queue', 'extend'].includes(kind) ? hostBlock(item.value, props.now) : '',
)
const originalEntry = original?.queue?.find((q) => q.user_id === props.user.id)
const titles = {
  claim: '申请独占',
  queue: '加入排队',
  extend: '续期',
  release: '释放服务器',
  cancel: '取消排队',
  details: '服务器详情',
  create: '添加成员',
  disable: '停用成员',
  enable: '启用成员',
  password: '修改密码',
  reset: '重置密码',
  connect: '连接服务器',
  remove: '移出服务器池',
}
const mine = computed(() => item.value?.lease?.user_id === props.user.id)
const queued = computed(() => item.value?.queue?.findIndex((q) => q.user_id === props.user.id) ?? -1)
const waiting = ref(kind === 'queue')
const title = computed(() => {
  if (kind === 'release' && original.lease.user_id !== props.user.id) return '强制释放'
  if (booking) return waiting.value ? (item.value.lease ? '加入排队' : '等待独占') : '申请独占'
  return titles[kind]
})
const sessions = ref(item.value?.sessions || [])
const checkable = computed(() => (booking || kind === 'details') && item.value.status !== 'offline')
const checking = ref(checkable.value)
const checkError = ref('')
let sessionsAt = Date.parse(item.value?.sessions_at)
function updateSessions(data) {
  // A direct check can finish after a newer dashboard update, or vice versa.
  const at = Date.parse(data.sessions_at)
  if (at < sessionsAt) return
  sessionsAt = at
  sessions.value = data.sessions || []
  checkError.value = data.sessions_known === false ? '请稍后重新检查。' : ''
}
watch(
  () => props.currentAsset,
  (asset) => {
    if (asset && checkable.value) updateSessions(asset)
  },
)
const stale = computed(() => {
  const a = item.value
  if (kind === 'create' && !props.options.manageUsers) return '未开启账号统一管理，暂时无法添加成员。'
  if (props.currentAsset === null) return '服务器已移出资源池。'
  if (kind === 'cancel' && (!originalEntry || a.queue[queued.value]?.id !== originalEntry.id))
    return mine.value ? '你已获得独占，无需取消排队。' : '原排队记录已结束。'
  if (kind === 'extend' || kind === 'release') {
    if (
      original.lease.id !== a.lease?.id ||
      original.lease.user_id !== a.lease.user_id ||
      a.status !== 'busy'
    )
      return '原独占已结束或正在交接，请查看最新状态。'
    if (kind === 'extend' && !a.lease.can_extend)
      return a.queue.length ? '已有成员排队，暂时无法续期。' : '当前独占无法继续续期。'
  }
  if (kind === 'remove' && (!a.removable || a.lease || a.queue.length))
    return '服务器状态已变化，暂时无法移出。'
  if (booking) {
    if (mine.value && a.status === 'busy') return '你已获得独占。'
    if (queued.value >= 0) return `你已在队列中，当前排第 ${queued.value + 1} 位。`
    if (['offline', 'pending', 'error', 'releasing'].includes(a.status))
      return `服务器当前状态为「${states[a.status]}」，请稍后再试。`
  }
  return ''
})
const held = computed(() => !!item.value?.lease || !!item.value?.queue?.length)
const mustWait = computed(() => held.value || sessions.value.some((s) => !s.mine))
const unavailable = computed(() => !!checkError.value && !held.value)
const blocked = computed(
  () => booking && (checking.value || unavailable.value || waiting.value !== mustWait.value),
)
const detailAsset = computed(() => {
  const asset = { ...item.value, sessions: sessions.value, sessions_known: !checkError.value }
  if (canShare(item.value)) asset.status = 'free'
  asset.status = assetState(asset)
  return asset
})
const useInput = ref()
async function focusUse() {
  await nextTick()
  useInput.value?.focus()
}
function chooseBooking(queue) {
  waiting.value = queue
  error.value = ''
  focusUse()
}
async function checkSessions(manual = false) {
  checking.value = true
  checkError.value = ''
  error.value = ''
  if (manual) emit('refresh')
  try {
    const result = await api('/assets/' + original.id + '/sessions')
    if (!Array.isArray(result?.sessions)) throw Error('未能确认在线人员')
    updateSessions(result)
  } catch (e) {
    checkError.value = e.message
  } finally {
    checking.value = false
    if (booking && !blocked.value) focusUse()
  }
}
onMounted(() => {
  if (checkable.value) checkSessions()
})
const maxExtra = computed(() => {
  const lease = item.value?.lease
  if (kind !== 'extend' || !lease) return 480
  return 480 - Math.round((Date.parse(lease.expires_at) - Date.parse(lease.started_at)) / 60000)
})
const minutes = ref(Math.min(booking ? 120 : 60, maxExtra.value)),
  purpose = ref(''),
  custom = ref(![30, 60, 120, 240].includes(minutes.value))
const fields = ref({ username: '', name: '', is_admin: false, password: '', current_password: '' })
const managed = computed(() => (original || props.user).jms_mode === 'managed')
const loading = ref(false),
  error = ref('')
const destructive = ['release', 'cancel', 'disable', 'remove'].includes(kind)
const copied = ref('')
let copyTimer
onUnmounted(() => clearTimeout(copyTimer))
function selectDuration(value) {
  minutes.value = value
  custom.value = false
}
async function copy(text, label) {
  try {
    await navigator.clipboard.writeText(text)
    copied.value = label + '已复制'
  } catch {
    copied.value = '请手动选择并复制'
  }
  clearTimeout(copyTimer)
  copyTimer = setTimeout(() => (copied.value = ''), 2500)
}
const close = () => {
  if (!loading.value) emit('close')
}
async function submit() {
  if (loading.value || blocked.value || stale.value || hostMessage.value) return
  const operation = booking ? (waiting.value ? 'queue' : 'claim') : kind
  error.value = ''
  const action = async () => {
    const data = fields.value
    if (booking) {
      if (!purpose.value.trim()) throw Error('请填写使用用途')
      return api('/assets/' + original.id + '/' + operation, 'POST', {
        minutes: minutes.value,
        purpose: purpose.value.trim(),
      })
    }
    if (kind === 'extend' || kind === 'release')
      return api(
        '/leases/' + original.lease.id + '/' + kind,
        'POST',
        kind === 'extend' ? { minutes: minutes.value } : {},
      )
    if (kind === 'cancel') return api('/queue/' + originalEntry.id, 'DELETE')
    if (kind === 'remove') return api('/inventory/' + original.id, 'DELETE')
    if (kind === 'create')
      return api('/users', 'POST', {
        username: data.username.trim(),
        name: data.name.trim(),
        password: data.password,
        is_admin: data.is_admin,
      })
    if (kind === 'disable' || kind === 'enable')
      return api('/users/' + original.id, 'PATCH', { active: kind === 'enable' })
    if (kind === 'password')
      return api('/password', 'POST', { current_password: data.current_password, password: data.password })
    if (kind === 'reset')
      return api('/users/' + original.id + '/password', 'POST', { password: data.password })
  }
  loading.value = true
  try {
    const result = await action()
    const msg = {
      claim: '独占申请已提交',
      queue: '已加入排队',
      cancel: '已取消排队',
      release: '已提交释放请求，正在确认回收状态',
      extend: '已提交续期请求',
      create: '成员已添加，登录和连接服务器使用同一个密码',
      remove: '已移出服务器池，原资产和账号已保留',
      password: '已更新密码',
      reset: '已重置密码',
      disable: '已停用成员',
      enable: '已启用成员',
    }
    if (kind === 'release') msg.release = result.pending ? '正在断开连接，确认后将自动释放' : '已释放服务器'
    emit('done', msg[operation] || title.value + '成功', result)
  } catch (e) {
    if (e.status === 409 || e.status === 404) emit('refresh')
    if (operation === 'claim' && e.status === 409 && e.sessions?.some((s) => !s.mine)) {
      // The preliminary check and the atomic claim may see different users.
      // Keep the entered purpose and duration when switching to the queue.
      updateSessions(e)
    } else if (operation === 'claim' && e.status === 503) checkError.value = e.message
    else error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>
<template>
  <Dialog :title="title" :locked="loading" @close="close">
    <template #status><span class="sub" role="status">{{ copied }}</span></template>
    <div v-if="item?.ip != null" class="identity">
      <span class="tile"><Server /></span>
      <div>
        <strong>{{ item.name }}</strong>
        <div class="sub code">{{ item.ip }} <span>·</span> {{ item.os || item.group }}</div>
      </div>
      <button v-if="kind !== 'connect'" class="icon push" title="复制地址" @click="copy(item.ip, '服务器地址')">
        <Copy />
      </button>
    </div>
    <div v-if="hostMessage && kind !== 'details' && !stale" class="notice warning" role="status">
      <Info />{{ hostMessage }}
    </div>
    <div v-if="stale">
      <div class="notice" role="status"><Info />{{ stale }}</div>
      <footer>
        <button class="btn" @click="close" :disabled="loading">关闭</button>
        <button
          v-if="currentAsset"
          class="btn primary"
          :disabled="loading"
          @click="emit('next', 'details', item)"
        >
          查看详情
        </button>
      </footer>
    </div>
    <div v-else-if="kind === 'details'">
      <HostHealth :health="item.health" :now="now" details />
      <dl class="details">
        <dt>资源组</dt>
        <dd>{{ item.group }}</dd>
        <dt>使用状态</dt>
        <dd>{{ checking && canShare(item) ? '核实中' : states[detailAsset.status] }}</dd>
        <template v-if="item.lease">
          <dt>独占人</dt>
          <dd>{{ item.lease.user_name }}</dd>
          <dt>用途</dt>
          <dd>{{ item.lease.purpose || '—' }}</dd>
          <dt>开始时间</dt>
          <dd>{{ stamp(item.lease.started_at) }}</dd>
          <dt>到期时间</dt>
          <dd>{{ stamp(item.lease.expires_at) }}</dd>
        </template>
        <dt>排队顺序</dt>
        <dd>{{ item.queue.map((q) => q.user_name).join(' → ') || '暂无排队' }}</dd>
      </dl>
      <div v-if="item.unexpected_sessions && !checkError" class="notice warning" role="alert">
        <TriangleAlert />独占期间检测到其他成员在线，请核对下方连接。
      </div>
      <div v-if="checking" class="notice" role="status"><LoaderCircle class="spin" />正在检查在线连接…</div>
      <div v-else-if="checkError" class="notice warning" role="alert">
        <Info /><span>使用人未知。{{ checkError }}</span>
        <button class="link push" @click="checkSessions(true)">重新检查</button>
      </div>
      <SessionList v-else-if="checkable" :sessions="sessions" :now="now">
        <button class="link push" @click="checkSessions(true)"><RefreshCw />重新检查</button>
      </SessionList>
      <div v-if="item.status === 'waiting'" class="notice">
        <Clock3 />已有成员等待独占，暂停新共享连接。排在首位的成员将在其他人断开后自动获得独占。
      </div>
      <div v-if="['error', 'releasing', 'pending'].includes(item.status)" class="notice">
        <Info />正在核对授权与会话，确认完成前不会分配给其他人。
      </div>
      <footer>
        <button type="button" class="btn" @click="close">关闭</button>
        <button
          v-if="
            item.removable &&
            !item.lease &&
            !item.queue.length &&
            !checking &&
            !checkError &&
            !sessions.length
          "
          class="btn danger-text"
          @click="emit('next', 'remove', item)"
        >
          移出服务器池
        </button>
        <button
          v-if="item.status === 'busy' && !mine && user.is_admin"
          class="btn danger-text"
          @click="emit('next', 'release', item)"
        >
          强制释放
        </button>
        <button
          v-if="mine && item.status === 'busy'"
          class="btn danger-text"
          @click="emit('next', 'release', item)"
        >
          释放
        </button>
        <button
          v-if="mine && item.status === 'busy' && item.lease.can_extend"
          class="btn primary"
          :disabled="!!hostMessage" :title="hostMessage" @click="emit('next', 'extend', item)"
        >
          续期
        </button>
        <button
          v-if="canShare(item) || (mine && item.status === 'busy')"
          class="btn primary"
          :disabled="!!hostMessage" :title="hostMessage" @click="emit('next', 'connect', item)"
        >
          连接
        </button>
        <button v-if="queued >= 0" class="btn" @click="emit('next', 'cancel', item)">取消排队</button>
        <button v-else-if="canShare(item)" class="btn" :disabled="!!hostMessage" :title="hostMessage" @click="emit('next', 'claim', item)">申请独占</button>
        <button
          v-else-if="['busy', 'waiting'].includes(item.status) && !mine"
          class="btn primary"
          :disabled="!!hostMessage" :title="hostMessage" @click="emit('next', 'queue', item)"
        >
          {{ item.status === 'waiting' ? '等待独占' : '加入排队' }}
        </button>
      </footer>
    </div>
    <ConnectionPanel
      v-else-if="kind === 'connect'"
      :item="original"
      :current-asset="item"
      :user="user"
      :options="options"
      :now="now"
      @close="close"
      @refresh="emit('refresh')"
      @next="(k, a) => emit('next', k, a)"
      @copy="copy"
    />
    <div v-else-if="blocked">
      <div v-if="checking" class="notice" role="status"><LoaderCircle class="spin" />正在检查在线连接…</div>
      <div v-else-if="unavailable" class="notice warning" role="alert">
        <TriangleAlert />使用人未知，暂时无法独占。{{ checkError }}
      </div>
      <div v-else-if="!mustWait" class="notice" role="status">
        <Info />当前没有其他人使用或排队，可以直接申请独占。
      </div>
      <template v-else>
        <div class="notice warning" role="alert">
          <TriangleAlert />
          <span v-if="item.lease"
            >{{ item.lease.user_name }} 正在独占，预计 {{ stamp(item.lease.expires_at) }} 到期。</span
          >
          <span v-else-if="item.queue.length">已有成员等待独占，新共享连接已暂停。</span>
          <span v-else>其他成员正在使用这台服务器。可等待他们断开后自动独占，现有连接会保留。</span>
        </div>
        <p v-if="item.queue.length" class="sub fine">
          排队顺序　{{ item.queue.map((q) => q.user_name).join(' → ') }}
        </p>
        <p v-if="checkError" class="sub fine">暂时无法核实在线人员。</p>
        <SessionList v-else :sessions="sessions" :now="now" />
        <p class="sub fine" v-if="sessions.some((s) => s.mine)">你自己的连接不影响申请独占。</p>
      </template>
      <footer>
        <button class="btn" @click="close">取消</button>
        <button v-if="!checking" class="btn" :class="{ primary: unavailable }" @click="checkSessions(true)">
          <RefreshCw />重新检查
        </button>
        <button v-if="!checking && !unavailable" class="btn primary" :disabled="!!hostMessage" @click="chooseBooking(mustWait)">
          {{ !mustWait ? '申请独占' : item.lease ? '加入排队' : '等待独占' }}
        </button>
      </footer>
    </div>
    <form v-else @submit.prevent="submit">
      <template v-if="['claim', 'extend', 'queue'].includes(kind)">
        <div v-if="waiting" class="notice">
          <Info /><span>
            {{ item.lease ? item.lease.user_name + ' 正在独占。' : '' }}
            {{ item.queue.length ? '前面有 ' + item.queue.length + ' 人排队。' : '' }}
            {{ !item.lease ? '排队后暂停新共享连接，已有连接不受影响。' : '' }}
            轮到你时会自动开始计时，可在「我的使用」中查看或取消排队。
          </span>
        </div>
        <p v-if="waiting && item.queue.length" class="sub fine">
          排队顺序　{{ item.queue.map((q) => q.user_name).join(' → ') }}
        </p>
        <SessionList v-if="waiting && !checkError && sessions.length" :sessions="sessions" :now="now" />
        <div v-if="kind === 'extend'" class="notice">
          <Clock3 />当前到期时间 {{ stamp(item.lease.expires_at) }}，最长可再续 {{ duration(maxExtra) }}。
        </div>
        <label class="label">{{ kind === 'extend' ? '续期' : '使用' }}时长</label>
        <div class="duration-row">
          <button
            v-for="m in [30, 60, 120, 240]"
            :key="m"
            type="button"
            :disabled="m > maxExtra"
            :class="{ picked: minutes === m && !custom }"
            @click="selectDuration(m)"
          >
            {{ duration(m) }}
          </button>
          <button type="button" :class="{ picked: custom }" @click="custom = true">自定义</button>
        </div>
        <div class="custom" v-if="custom">
          <input type="number" v-model.number="minutes" :min="15" :max="maxExtra" required step="1" />
          分钟（15–{{ maxExtra }}）
        </div>
        <div class="sub line" v-if="!waiting">
          <Clock3 />预计到期
          {{ stamp((kind === 'extend' ? Date.parse(item.lease.expires_at) : now) + minutes * 60000) }}
        </div>
        <template v-if="kind !== 'extend'">
          <label class="label" for="use">使用用途</label>
          <textarea
            ref="useInput"
            v-model="purpose"
            id="use"
            required
            maxlength="200"
            rows="3"
            placeholder="例如：验证新版本接口，预计用时 1 小时"
            autofocus
          ></textarea>
        </template>
        <div class="sub fine">到期或释放会结束本次授权及对应连接。有人排队时不可续期。</div>
      </template>
      <template v-if="kind === 'create'">
        <label class="label" for="account">用户名</label>
        <input
          id="account"
          required
          v-model="fields.username"
          placeholder="请输入用户名"
          autofocus
          autocomplete="off"
        />
        <label class="label" for="uname">姓名</label
        ><input id="uname" required v-model="fields.name" placeholder="请输入显示名称" />
      </template>
      <div v-if="kind === 'reset'" class="desc">为 {{ item.name }}（{{ item.username }}）重置登录密码。</div>
      <template v-if="kind === 'password'"
        ><label class="label" for="old">当前密码</label
        ><input
          type="password"
          id="old"
          required
          autocomplete="current-password"
          v-model="fields.current_password"
      /></template>
      <template v-if="['create', 'password', 'reset'].includes(kind)">
        <label class="label" for="pwd">{{ kind === 'create' ? '初始密码' : '新密码' }}</label>
        <input
          type="password"
          id="pwd"
          v-model="fields.password"
          required
          minlength="8"
          maxlength="128"
          placeholder="至少 8 个字符"
          autocomplete="new-password"
        />
        <label class="check" v-if="kind === 'create'"
          ><input type="checkbox" v-model="fields.is_admin" />设置为 ServerHub 管理员</label
        >
        <div class="sub fine">
          {{
            kind === 'create'
              ? '登录 ServerHub 和连接服务器使用同一个密码。'
              : managed
                ? '修改后，登录 ServerHub 和连接服务器都使用新密码。'
                : '此密码仅用于登录 ServerHub。连接服务器时，仍需输入原有的个人连接密码。'
          }}
        </div>
      </template>
      <p class="desc" v-if="kind === 'disable' || kind === 'enable'">
        确认{{ kind === 'enable' ? '启用' : '停用' }}成员 {{ item.name }} 的{{
          managed ? '登录和连接账号' : 'ServerHub 账号'
        }}？
      </p>
      <p class="desc" v-if="kind === 'remove'">
        确认从服务器池移出 {{ item.name }}？服务器、托管账号和历史记录均会保留，以后可重新导入。
      </p>
      <div v-if="kind === 'release'" class="notice warning">
        <TriangleAlert />{{
          mine
            ? '确认结束本次独占？请先保存工作。'
            : '确认强制结束 ' + item.lease.user_name + ' 的独占？请先与使用人确认。'
        }}释放后将撤销本次授权并断开相关会话。
      </div>
      <p class="desc" v-if="kind === 'cancel'">
        当前排在第 {{ queued + 1 }} 位。取消后如需再次申请，将从队尾开始排队。
      </p>
      <p v-if="error" role="alert" class="danger-text">{{ error }}</p>
      <footer>
        <button
          v-if="kind === 'claim' && waiting"
          class="btn"
          type="button"
          :disabled="loading"
          @click="chooseBooking(false)"
        >
          返回
        </button>
        <button v-else class="btn" type="button" :disabled="loading" @click="close">返回</button>
        <button
          class="btn"
          :class="destructive ? 'danger' : 'primary'"
          :disabled="loading || !!hostMessage || (kind === 'extend' && minutes > maxExtra)"
        >
          <LoaderCircle v-if="loading" class="spin" />{{
            loading
              ? '处理中…'
              : kind === 'cancel'
                ? '确认取消'
                : kind === 'release'
                  ? '确认释放'
                  : '确认' + title
          }}
        </button>
      </footer>
    </form>
  </Dialog>
</template>
