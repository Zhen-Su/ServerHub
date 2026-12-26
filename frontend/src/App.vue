<script setup>
import { computed, ref, watch, onMounted, onUnmounted, defineAsyncComponent } from 'vue'
import {
  Server,
  Layers,
  History,
  Users,
  Bell,
  ChevronDown,
  RefreshCw,
  Plus,
  Search,
  LogOut,
  KeyRound,
  Clock3,
  UserRound,
  ArrowRight,
  Info,
  Eye,
  EyeOff,
  LockKeyhole,
  LoaderCircle,
  ShieldCheck,
  Network,
  FolderCog,
  X,
} from 'lucide-vue-next'
import { api, apiRoot, readSsoError, stamp, avatarType, assetState, sharing, onlinePeople } from './api'
import { useUpdates } from './useUpdates'
import StatArt from './StatArt.vue'
import Pool from './Pool.vue'
import ActionModal from './ActionModal.vue'
import RegisterServer from './RegisterServer.vue'
import GroupManager from './GroupManager.vue'
import AssignGroups from './AssignGroups.vue'
const WebTerminal = defineAsyncComponent(() => import('./WebTerminal.vue'))
const MemberAccess = defineAsyncComponent(() => import('./MemberAccess.vue'))
const options = ref({})

const profile = ref(null),
  user = computed(() => profile.value?.user)
const tabs = computed(() => [
  ['pool', '服务器池', Server],
  ['mine', '我的使用', Layers],
  ['history', '使用记录', History],
  ...(user.value?.is_admin ? [['members', '成员管理', Users]] : []),
])
const page = ref('pool')
const assets = ref([]),
  groups = ref([]),
  history = ref([]),
  members = ref([])
const groupOptions = computed(() => [{ id: null, name: '默认分组' }, ...groups.value])
const terminal = ref(null),
  modal = ref(null),
  menu = ref(''),
  msg = ref(''),
  problem = ref(''),
  loading = ref(false)
const localLogin = ref(false),
  username = ref(''),
  password = ref(''),
  loginError = ref(''),
  showPwd = ref(false)
const now = ref(Date.now()),
  last = ref(null),
  keyword = ref(''),
  scope = ref(''),
  eventType = ref('')
const owned = (a) => a.lease?.user_id === user.value?.id
const currentAsset = computed(() => {
  const original = modal.value?.item
  if (original?.ip == null) return undefined
  return assets.value.find((a) => a.id === original.id) ?? null
})
const position = (a) => a.queue.findIndex((q) => q.user_id === user.value?.id) + 1
let timer,
  changeTimer,
  toastTimer,
  refreshInFlight = false,
  refreshAgain = false,
  delta = 0,
  generation = 0
const connected = useUpdates(user, queueRefresh, expireSession)
const notices = computed(() =>
  assets.value
    .filter((a) => a.unexpected_sessions || owned(a) || position(a) || (sharing(a) && a.queue.length))
    .map((a) => ({
      asset: a,
      title: a.unexpected_sessions ? a.name + ' · 独占期间有其他人在线' : owned(a)
        ? a.status === 'busy'
          ? a.name + ' · 独占中'
          : a.name + ' · 状态待确认'
        : a.name + (position(a) ? ' · 等待独占' : ' · 有人等待独占'),
      detail: a.unexpected_sessions ? '请查看服务器详情，核对在线人员' : owned(a)
        ? '预计 ' + stamp(a.lease.expires_at) + ' 到期'
        : position(a)
          ? '当前第 ' + position(a) + ' 位，轮到后自动开始'
          : '正在共享使用，完成工作后请断开连接',
    })),
)
const records = computed(() =>
  history.value.filter(
    (e) =>
      (!eventType.value || e.action === eventType.value) &&
      (!scope.value || e.user_id === user.value.id) &&
      [e.user_name, e.asset_name, e.detail]
        .join(' ')
        .toLowerCase()
        .includes(keyword.value.toLowerCase().trim()),
  ),
)
const people = computed(() =>
  members.value.filter((u) =>
    (u.username + ' ' + u.name).toLowerCase().includes(keyword.value.toLowerCase().trim()),
  ),
)
function notify(message) {
  msg.value = message
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => {
    msg.value = ''
  }, 3500)
}
function open(kind, item = null, resume = false) {
  menu.value = ''
  // Keep the active transport independent from the web login lifetime.
  if (kind === 'terminal') {
    terminal.value = { item, user: user.value, account: options.value.account, resume }
    modal.value = null
    return
  }
  modal.value = { kind, item }
}
function closeModal() {
  const kind = modal.value?.kind
  modal.value = null
  if (['details', 'connect', 'claim', 'queue'].includes(kind)) refresh()
}
function navigate(id) {
  page.value = id
  menu.value = ''
  keyword.value = ''
  scope.value = ''
  eventType.value = ''
  if (location.hash !== '#' + id) window.location.hash = id
  window.scrollTo(0, 0)
  refresh()
}
function onHash() {
  const id = location.hash.slice(1)
  if (page.value !== id && tabs.value.some((t) => t[0] === id)) navigate(id)
}
function toggle(id) {
  menu.value = menu.value === id ? '' : id
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    notify('已复制 ' + text)
  } catch {
    notify('复制失败，请手动选择 ' + text)
  }
}
function expireSession() {
  clearSession()
  loginError.value = '登录已失效，请重新登录'
}
function queueRefresh() {
  if (!user.value || changeTimer) return
  changeTimer = setTimeout(() => {
    changeTimer = null
    if (refreshInFlight) refreshAgain = true
    else refresh()
  }, 80)
}
async function refresh(manual = false) {
  const viewer = user.value
  if (!viewer) return
  clearTimeout(changeTimer)
  changeTimer = null
  refreshAgain = false
  const seq = ++generation
  refreshInFlight = true
  if (manual) loading.value = true
  const target = page.value
  try {
    const [board, extra] = await Promise.all([
      api('/dashboard'),
      target === 'history' ? api('/history') : target === 'members' ? api('/users') : null,
    ])
    if (seq !== generation || user.value !== viewer) return
    if (board.user_id && board.user_id !== viewer.id) {
      clearSession()
      loginError.value = '登录账号已切换，请刷新页面。'
      return
    }
    options.value = {
      manageAssets: board.manage_assets,
      manageUsers: profile.value.manage_users,
      terminal: board.terminal_enabled,
      account: board.ssh_account,
    }
    if (last.value) {
      const switched = board.assets.find(
        (a) =>
          owned(a) &&
          !assets.value.some((x) => x.id === a.id && owned(x)) &&
          assets.value.some((x) => x.id === a.id && position(x)),
      )
      if (switched) notify('排队成功，已为你分配 ' + switched.name)
    }
    groups.value = board.groups ?? []
    assets.value = board.assets.map((a) => ({
      ...a,
      sessions_at: board.sessions_at,
      status: assetState(a),
      people: onlinePeople(a.sessions),
    }))
    delta = Date.parse(board.now) - Date.now()
    now.value = Date.now() + delta
    last.value = stamp(now.value, false) + ':' + String(new Date(now.value).getSeconds()).padStart(2, '0')
    if (target === 'history') history.value = extra
    if (target === 'members') members.value = extra
    problem.value = ''
    if (manual) notify('已更新服务器状态')
  } catch (e) {
    if (seq !== generation) return
    if (e.status === 401) expireSession()
    else problem.value = e.message
  } finally {
    if (seq === generation) {
      refreshInFlight = false
      if (refreshAgain) queueRefresh()
    }
    if (manual) loading.value = false
  }
}
async function sync() {
  loading.value = true
  try {
    const result = await api('/sync', 'POST', {})
    await refresh()
    notify('已同步 ' + result.count + ' 台服务器')
  } catch (e) {
    notify(e.message)
  } finally {
    loading.value = false
  }
}
function clearSession() {
  generation++
  clearTimeout(changeTimer)
  changeTimer = null
  refreshAgain = false
  refreshInFlight = false
  menu.value = ''
  modal.value = null
  last.value = null
  if (profile.value) profile.value.user = null
  assets.value = []
  groups.value = []
  options.value = {}
  history.value = []
  members.value = []
  localLogin.value = false
  password.value = ''
  showPwd.value = false
  loginError.value = ''
  problem.value = ''
}
async function logout() {
  try {
    await api('/logout', 'POST', {})
    clearSession()
    location.hash = ''
    page.value = 'pool'
  } catch (e) {
    notify(e.message)
  }
}
async function login() {
  loading.value = true
  loginError.value = ''
  try {
    await api('/login', 'POST', { username: username.value.trim(), password: password.value })
    clearSession()
    profile.value = await api('/me')
    navigate('pool')
  } catch (e) {
    loginError.value = e.message
  } finally {
    loading.value = false
  }
}
async function start() {
  loginError.value = ''
  loading.value = true
  try {
    profile.value = await api('/me')
    const error = readSsoError()
    if (error) {
      if (user.value) notify(error)
      else loginError.value = error
    }
    const terminalId = new URLSearchParams(location.search).get('terminal')
    if (terminalId) window.history.replaceState(null, '', '/')
    if (user.value) {
      onHash()
      await refresh()
      if (terminalId && user.value?.sso) {
        const target = assets.value.find(a => a.id === terminalId)
        if (target) open('terminal', target, true)
        else notify('服务器暂不可用，请重新确认访问权限。')
      }
    }
  } catch (e) {
    loginError.value = e.message
  } finally {
    loading.value = false
  }
}
function done(message) {
  modal.value = null
  notify(message)
  refresh()
}
function hide() {
  menu.value = ''
}
function key(e) {
  if (e.key === 'Escape') hide()
}
onMounted(() => {
  start()
  timer = setInterval(() => (now.value = Date.now() + delta), 1000)
  document.addEventListener('click', hide)
  document.addEventListener('keydown', key)
  window.addEventListener('hashchange', onHash)
})
watch(page, () => (document.title = tabs.value.find((t) => t[0] === page.value)?.[1] + ' · ServerHub'))
onUnmounted(() => {
  clearInterval(timer)
  clearTimeout(changeTimer)
  clearTimeout(toastTimer)
  document.removeEventListener('click', hide)
  document.removeEventListener('keydown', key)
  window.removeEventListener('hashchange', onHash)
})
</script>
<template>
  <div v-if="!profile && !loginError" class="splash"><LoaderCircle class="spin" /> 正在连接 ServerHub</div>
  <div v-else-if="!user" class="sign-in">
    <div class="sign-card">
      <div class="sign-art">
        <div class="brand"><img src="/logo.svg" />ServerHub</div>
        <div class="sign-copy">
          <h1>服务器管理</h1>
          <p>共享服务器可直接连接，需要单独使用时申请独占。</p>
        </div>
        <StatArt type="all" />
        <div class="sign-caption">
          <ShieldCheck />个人账号登录 · 独占到期自动释放
        </div>
      </div>
      <section v-if="profile?.sso_enabled && !localLogin" class="sign-fields">
        <h2>登录工作台</h2>
        <p v-if="profile.sso_mock" class="sub">当前为本机测试环境，请选择模拟身份登录。</p>
        <p v-else class="sub">使用公司账号登录，访问已授权的服务器。</p>
        <p v-if="loginError" role="alert" class="danger-text">{{ loginError }}</p>
        <a :href="apiRoot + '/sso/start'" class="btn primary login-button">
          <ShieldCheck />{{ profile.sso_mock ? '模拟 SSO 登录' : '公司 SSO 登录' }}<ArrowRight />
        </a>
        <button type="button" class="link" @click="localLogin = true; loginError = ''">使用本地账号登录</button>
      </section>
      <form v-else-if="profile" @submit.prevent="login" class="sign-fields">
        <h2>登录工作台</h2>
        <p class="sub">使用 ServerHub 账号登录</p>
        <label class="label" for="username">用户名</label>
        <div class="control">
          <UserRound /><input
            autofocus
            id="username"
            autocomplete="username"
            required
            v-model="username"
            placeholder="请输入用户名"
          />
        </div>
        <label class="label" for="password">密码</label>
        <div class="control">
          <LockKeyhole /><input
            id="password"
            autocomplete="current-password"
            required
            v-model="password"
            :type="showPwd ? 'text' : 'password'"
            placeholder="请输入密码"
          /><button
            class="icon"
            type="button"
            :aria-label="showPwd ? '隐藏密码' : '显示密码'"
            @click="showPwd = !showPwd"
          >
            <EyeOff v-if="showPwd" /><Eye v-else />
          </button>
        </div>
        <p v-if="loginError" role="alert" class="danger-text">{{ loginError }}</p>
        <button class="btn primary login-button" :disabled="loading">
          {{ loading ? '登录中…' : '登录' }} <ArrowRight />
        </button>
        <button v-if="profile.sso_enabled" type="button" class="link" :disabled="loading"
          @click="localLogin = false; loginError = ''; password = ''; showPwd = false">
          返回 SSO 登录
        </button>
      </form>
      <section v-else class="sign-fields">
        <p>{{ loginError }}</p>
        <button class="btn" @click="start">重试</button>
      </section>
    </div>
  </div>
  <template v-else>
    <header class="top">
      <div class="wrap bar">
        <a class="brand" href="#pool" @click.prevent="navigate('pool')"
          ><img src="/logo.svg" alt="" />ServerHub</a
        >
        <nav>
          <button v-for="t in tabs" :key="t[0]" :class="{ active: page === t[0] }" @click="navigate(t[0])">
            <component :is="t[2]" />{{ t[1] }}
          </button>
        </nav>
        <div class="right" @click.stop>
          <div class="dropdown">
            <button class="icon alert" aria-label="使用提醒" @click="toggle('notes')">
              <Bell /><i v-if="notices.length" />
            </button>
            <div class="pop notes" v-if="menu === 'notes'">
              <b>使用提醒</b>
              <button v-for="n in notices" :key="n.asset.id" @click="open('details', n.asset)">
                <Clock3 /><span
                  >{{ n.title }}<small>{{ n.detail }}</small></span
                >
              </button>
              <div v-if="!notices.length" class="sub">当前没有独占或排队</div>
            </div>
          </div>
          <div class="dropdown account">
            <button class="profile" @click="toggle('profile')">
              <span class="avatar main-face">{{ user.name[0] }}</span><span>{{ user.name }}</span
              ><ChevronDown />
            </button>
            <div class="pop account-pop" v-if="menu === 'profile'">
              <div class="pop-title">
                <b>{{ user.name }}</b>
                <template v-if="!user.is_admin || user.name !== '管理员'">
                  · {{ user.is_admin ? '管理员' : '成员' }}
                </template>
                <small>{{ user.username }}</small>
              </div>
              <button v-if="user.password_from_config" @click="menu = ''; notify('请修改 .env 中的 ADMIN_PASSWORD 并重启后端。')">
                <KeyRound />密码设置说明
              </button>
              <button v-else-if="!user.sso" @click="open('password')"><KeyRound />修改密码</button>
              <button @click="logout"><LogOut />退出登录</button>
            </div>
          </div>
        </div>
      </div>
    </header>
    <main class="wrap">
      <div class="page-title">
        <div class="heading">
          <h1>{{ tabs.find((t) => t[0] === page)?.[1] }}</h1>
          <span v-if="last || problem" class="last" role="status" :title="last ? '上次刷新 ' + last : undefined">
            <i :class="{ bad: problem, polling: !connected && !problem }" />
            {{ problem ? '同步中断' : connected ? '实时同步' : '定时刷新' }}
          </span>
        </div>
        <div class="tools">
          <button v-if="problem || (last && !connected)" class="btn" :disabled="loading" @click="refresh(true)">
            <RefreshCw :class="{ spin: loading }" />{{ problem ? '立即重试' : '刷新' }}
          </button>
          <button
            class="btn primary"
            v-if="page === 'members'"
            :disabled="!options.manageUsers"
            @click="open('create')"
          >
            <Plus />添加成员
          </button>
          <button v-if="page === 'pool' && user.is_admin" class="btn" :disabled="!last" @click="open('groups')">
            <FolderCog />管理分组
          </button>
          <button v-if="page === 'pool' && user.is_admin" class="btn" :disabled="loading" @click="sync">
            <Network />同步资产
          </button>
          <button
            class="btn primary"
            v-if="page === 'pool' && user.is_admin && options.manageAssets"
            @click="open('register')"
          >
            <Plus />接入服务器
          </button>
        </div>
      </div>
      <div class="notice warning" v-if="problem"><Info />{{ problem }}</div>
      <div v-if="page === 'members' && options.manageUsers === false" class="notice warning">
        <Info />未开启账号统一管理，暂时无法添加成员。
      </div>
      <Pool
        v-if="page === 'pool' || page === 'mine'"
        :key="page + user.id"
        :assets="assets"
        :groups="groupOptions"
        :page="page"
        :user="user"
        :now="now"
        :ready="!!last"
        @open="open"
        @copy="copy"
        @navigate="navigate"
      />
      <section v-else-if="page === 'history'" class="panel">
        <div class="toolbar">
          <div class="control search">
            <Search /><input v-model="keyword" placeholder="搜索服务器、使用人或用途" />
          </div>
          <div class="select">
            <select v-model="eventType" aria-label="记录类型">
              <option value="">全部操作</option>
              <option v-for="e in new Set(history.map((x) => x.action))" :key="e">{{ e }}</option></select
            ><ChevronDown />
          </div>
          <button class="btn" :class="{ picked: scope }" @click="scope = scope ? '' : 'mine'">
            <UserRound />仅看自己
          </button>
          <div class="push sub">最近 {{ history.length }} 条记录</div>
        </div>
        <div class="scroll">
          <table class="events">
            <thead>
              <tr>
                <th>操作时间</th>
                <th>服务器</th>
                <th>操作人</th>
                <th>操作</th>
                <th>详情</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in records" :key="row.id">
                <td class="code">{{ new Date(row.at).getFullYear() }}-{{ stamp(row.at) }}</td>
                <td>
                  <strong>{{ row.asset_name }}</strong>
                </td>
                <td>{{ row.user_name }}</td>
                <td>
                  <span class="label-event">{{ row.action }}</span>
                </td>
                <td class="sub wide">{{ row.detail }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="!records.length" class="empty"><History />没有符合条件的使用记录</div>
      </section>
      <section v-else-if="page === 'members'" class="panel">
        <div class="toolbar">
          <div class="control search">
            <Search /><input v-model="keyword" placeholder="搜索姓名或用户名" />
          </div>
          <div class="sub push">共 {{ people.length }} 位成员</div>
        </div>
        <div class="scroll">
          <table class="members">
            <thead>
              <tr>
                <th>成员姓名</th>
                <th>用户名</th>
                <th>账号管理</th>
                <th>角色</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="p in people" :key="p.id">
                <td>
                  <div class="person">
                    <span class="avatar" :class="avatarType(p.name)">{{ p.name[0] }}</span>{{ p.name }}
                    <small v-if="p.id === user.id">我</small>
                  </div>
                </td>
                <td>{{ p.username }}</td>
                <td v-if="p.sso">企业 SSO</td>
                <td v-else title="登录网站和连接服务器使用同一个密码">本地账号</td>
                <td>{{ p.is_admin ? '管理员' : '普通成员' }}</td>
                <td>
                  <span class="badge" :class="p.active ? 'free' : 'offline'">{{
                    p.active ? '正常' : '已停用'
                  }}</span>
                </td>
                <td>
                  <div class="actions">
                    <span v-if="p.password_from_config" class="sub" title="密码由部署配置统一管理">配置管理</span>
                    <button v-else-if="!p.sso" class="link" @click="open(p.id === user.id ? 'password' : 'reset', p)">
                      {{ p.id === user.id ? '修改密码' : '重置密码' }}
                    </button>
                    <button
                      v-if="!p.password_from_config && p.id !== user.id"
                      class="link"
                      @click="open('access', p)"
                    >服务器权限</button>
                    <button
                      v-if="p.id !== user.id && !p.password_from_config"
                      class="link"
                      :class="{ 'danger-text': p.active }"
                      @click="open(p.active ? 'disable' : 'enable', p)"
                    >
                      {{ p.active ? '停用' : '启用' }}
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="!people.length" class="empty"><Users />没有符合条件的成员</div>
      </section>
    </main>
    <GroupManager
      v-if="modal?.kind === 'groups' && user.is_admin"
      :groups="groups"
      :assets="assets"
      @close="closeModal"
      @changed="refresh()"
    />
    <AssignGroups
      v-else-if="modal?.kind === 'assign' && user.is_admin"
      :groups="groupOptions"
      :assets="assets"
      :single-id="modal.item?.id"
      @manage="open('groups')"
      @close="closeModal"
      @done="done"
    />
    <RegisterServer
      v-else-if="modal?.kind === 'register' && user.is_admin"
      :groups="groupOptions"
      :account="options.account"
      @close="closeModal"
      @done="done"
    />
    <MemberAccess
      v-else-if="modal?.kind === 'access' && user.is_admin"
      :member="modal.item"
      @close="closeModal"
      @changed="refresh()"
    />
    <ActionModal
      v-else-if="modal"
      v-bind="modal"
      :current-asset="currentAsset"
      :key="modal.kind"
      :user="user"
      :options="options"
      :now="now"
      @close="closeModal"
      @refresh="refresh"
      @done="done"
      @next="open"
    />
  </template>
  <WebTerminal
    v-if="terminal"
    v-bind="terminal"
    :current-asset="assets.find(a => a.id === terminal.item.id)"
    :now="now"
    :expired="user?.id !== terminal.user.id"
    @close="terminal = null; refresh()"
  />
  <Transition
    ><div v-if="msg && !modal" role="status" class="toast">
      <Info />{{ msg }}<button aria-label="关闭提示" @click="msg = ''"><X /></button></div
  ></Transition>
</template>
