<script setup>
import { ref, computed, watch } from 'vue'
import {
  Cpu,
  Server,
  Terminal,
  ArrowUpDown,
  Search,
  ChevronDown,
  ChevronRight,
  ChevronLeft,
  Copy,
  MoreHorizontal,
  Clock3,
  LayoutGrid,
  List,
  UsersRound,
  X,
  ArrowRight,
  LoaderCircle,
  Database,
  Pencil,
  ListChecks,
} from 'lucide-vue-next'
import { avatarType, canShare, countdown, currentHealth, hostBlock, sessionName, sharing, stamp, states } from './api'
import StatArt from './StatArt.vue'
import HostHealth from './HostHealth.vue'
const props = defineProps({
  assets: Array,
  groups: Array,
  page: String,
  user: Object,
  now: Number,
  ready: Boolean,
})
const emit = defineEmits(['open', 'copy', 'navigate'])
const hostAttrs = (a) => {
  const reason = hostBlock(a, props.now)
  return { disabled: !!reason, title: reason || undefined }
}
const owned = (a) => a.lease?.user_id === props.user.id
const position = (a) => a.queue.findIndex((q) => q.user_id === props.user.id) + 1
const mine = props.page === 'mine'
function matches(type, a) {
  if (type === 'all') return !mine || owned(a) || sharing(a) || position(a) > 0
  if (type === 'mine') return owned(a)
  if (type === 'queue') return position(a) > 0
  if (type === 'connected') return sharing(a)
  return type === a.status
}
const who = (person) => (person.mine ? '我' : sessionName(person))
const peopleSummary = (a) =>
  a.people.map((s) => sessionName(s) + (s.username ? ' (' + s.username + ')' : '')).join('、')
const view = ref(localStorage.getItem('view') || 'list')
const group = ref(''),
  healthFilter = ref(''),
  filter = ref('all'),
  search = ref(''),
  index = ref(1),
  sort = ref(''),
  reverse = ref(false)
const canGroup = computed(() => !mine && props.user.is_admin)
watch(() => props.groups, (groups) => {
  if (group.value !== '' && !groups.some((g) => g.id === group.value)) group.value = ''
})
const stats = computed(() =>
  (mine
    ? [
        ['all', '全部使用'],
        ['connected', '我的共享'],
        ['mine', '我的独占'],
        ['queue', '我的排队'],
      ]
    : [
        ['all', '全部服务器'],
        ['free', '空闲'],
        ['shared', '共享中'],
        ['busy', '独占中'],
      ]
  ).map(([type, label]) => ({ type, label, value: props.assets.filter((a) => matches(type, a)).length })),
)
const optionList = computed(() =>
  mine
    ? { all: '全部使用', connected: '我的共享', mine: '我的独占', queue: '我的排队' }
    : {
        all: '使用状态',
        ...Object.fromEntries(
          Object.entries(states).filter(
            ([k]) =>
              ['free', 'busy', 'shared', filter.value].includes(k) ||
              props.assets.some((a) => a.status === k),
          ),
        ),
        mine: '我的独占',
      },
)
const remaining = (a) => (a.lease ? (Date.parse(a.lease.expires_at) - props.now) / 1000 : 0)
const rows = computed(() => {
  const term = search.value.toLowerCase().trim()
  const result = props.assets.filter(
    (a) =>
      matches(filter.value, a) &&
      (!healthFilter.value || currentHealth(a.health, props.now).host === healthFilter.value) &&
      (group.value === '' || a.group_id === group.value) &&
      [a.name, a.ip, a.os, a.group, a.lease?.user_name, peopleSummary(a)]
        .join(' ')
        .toLowerCase()
        .includes(term),
  )
  if (sort.value)
    result.sort((a, b) => {
      const val =
        sort.value === 'time'
          ? (a.lease ? remaining(a) : 1e8) - (b.lease ? remaining(b) : 1e8)
          : a.name.localeCompare(b.name, 'en', { numeric: true })
      return reverse.value ? -val : val
    })
  return result
})
const perPage = ref(10),
  totalPages = computed(() => Math.max(1, Math.ceil(rows.value.length / perPage.value)))
const visible = computed(() =>
  rows.value.slice((index.value - 1) * perPage.value, index.value * perPage.value),
)
const pages = computed(() => {
  const start = Math.max(1, Math.min(index.value - 2, totalPages.value - 4))
  return Array.from({ length: Math.min(5, totalPages.value) }, (_, i) => i + start)
})
watch([search, filter, group, healthFilter, perPage], () => (index.value = 1))
watch(totalPages, (p) => (index.value = Math.min(p, index.value)))
watch(view, (v) => localStorage.setItem('view', v))
function order(key) {
  if (sort.value !== key) {
    sort.value = key
    reverse.value = false
  } else if (!reverse.value) {
    reverse.value = true
  } else {
    sort.value = ''
    reverse.value = false
  }
  index.value = 1
}
function move(p) {
  index.value = p
  document.querySelector('.toolbar').scrollIntoView({ block: 'start', behavior: 'smooth' })
}
function clear() {
  search.value = ''
  group.value = ''
  healthFilter.value = ''
  filter.value = 'all'
}
function show(kind, a) {
  emit('open', kind, a)
}
function category(a) {
  if (/gpu/i.test(a.group + ' ' + a.name)) return ['violet', Cpu]
  if (/db|cache|公共/.test(a.name + ' ' + a.group)) return ['orange', Database]
  return [/测试|qa/i.test(a.group + ' ' + a.name) ? 'cyan' : 'blue', Server]
}
</script>
<template>
  <div class="stats">
    <button
      v-for="s in stats"
      :key="s.type"
      :class="['stat', s.type, { selected: s.type === filter && (filter !== 'all' || mine) }]"
      @click="filter = filter === s.type && !mine ? 'all' : s.type"
      :aria-pressed="s.type === filter"
    >
      <span
        ><span class="stat-label">{{ s.label }}</span
        ><span class="counter">{{ ready ? s.value : '–' }}<small>台</small></span></span
      >
      <StatArt :type="s.type" />
    </button>
  </div>
  <section class="panel">
    <div class="toolbar">
      <div class="control search">
        <Search /><input
          placeholder="搜索名称、IP、分组或使用人"
          v-model="search"
          aria-label="搜索名称、IP、分组或使用人"
        /><button v-if="search" class="icon" aria-label="清空搜索" @click="search = ''"><X /></button>
      </div>
      <div class="select group-filter">
        <select v-model="group" aria-label="资源组">
          <option value="">全部资源组</option>
          <option v-for="g in groups" :key="g.id ?? 'default'" :value="g.id">{{ g.name }}</option></select
        ><ChevronDown />
      </div>
      <div class="select">
        <select v-model="healthFilter" aria-label="主机状态">
          <option value="">主机状态</option>
          <option value="online">主机在线</option>
          <option value="offline">主机离线</option>
          <option value="unknown">主机未知</option>
        </select>
        <ChevronDown />
      </div>
      <div class="select">
        <select v-model="filter" aria-label="使用状态">
          <option v-for="(s, k) in optionList" :key="k" :value="k">{{ s }}</option></select
        ><ChevronDown />
      </div>
      <button v-if="canGroup" class="btn batch-group" :disabled="!assets.length" @click="show('assign')">
        <ListChecks />批量分组
      </button>
      <div class="push view-mode">
        <button
          :class="{ active: view === 'list' }"
          title="列表视图"
          aria-label="列表视图"
          @click="view = 'list'"
        >
          <List />
        </button>
        <button
          :class="{ active: view === 'grid' }"
          title="卡片视图"
          aria-label="卡片视图"
          @click="view = 'grid'"
        >
          <LayoutGrid />
        </button>
      </div>
    </div>
    <div :class="['asset-view', view]">
      <table class="asset-table">
        <thead>
          <tr>
            <th>
              <button class="sort" :class="{ sorted: sort === 'name' }" @click="order('name')">
                服务器名称 <ArrowUpDown />
              </button>
            </th>
            <th>资源组</th>
            <th>操作系统</th>
            <th>主机状态</th>
            <th>使用状态</th>
            <th>当前使用人</th>
            <th>
              <button class="sort" :class="{ sorted: sort === 'time' }" @click="order('time')">
                独占剩余 <ArrowUpDown />
              </button>
            </th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in visible" :key="a.id" :class="{ off: a.status === 'offline', own: owned(a) }">
            <td class="first">
              <div class="identity">
                <span :class="['tile', category(a)[0]]"><component :is="category(a)[1]" /></span>
                <div class="asset-caption">
                  <button class="name" :title="a.name" @click="show('details', a)">{{ a.name }}</button>
                  <button v-if="a.ip" class="copy code" :title="'复制 ' + a.ip" @click="emit('copy', a.ip)">
                    {{ a.ip }}<Copy />
                  </button>
                </div>
              </div>
            </td>
            <td data-label="资源组" class="group-col">
              <button
                v-if="canGroup"
                class="edit-group"
                :title="a.group + ' · 调整分组'"
                :aria-label="'调整 ' + a.name + ' 的分组，当前为' + a.group"
                @click="show('assign', a)"
              ><span class="single">{{ a.group }}</span><Pencil /></button>
              <span v-else class="single" :title="a.group">{{ a.group }}</span>
            </td>
            <td data-label="操作系统" class="os-col">
              <span class="single" :title="a.os">{{ a.os || '—' }}</span>
            </td>
            <td data-label="主机状态" class="health-col">
              <HostHealth :health="a.health" :now="now" />
            </td>
            <td class="status-col">
              <span
                :class="['badge', a.status]"
                :title="a.sessions_known === false ? '使用人未知' : ''"
                >{{ states[a.status] }}</span
              >
            </td>
            <td :data-label="a.lease ? '独占人' : '在线人员'" class="holder-col">
              <button
                v-if="a.lease"
                class="person holder"
                :title="a.lease.user_name + (a.people.length ? ' · 在线人员 ' + peopleSummary(a) : '')"
                @click="show('details', a)"
              >
                <span class="avatar" :class="owned(a) ? 'main-face' : avatarType(a.lease.user_name)">{{
                  a.lease.user_name[0]
                }}</span>
                <span class="holder-name">
                  <span :class="{ 'own-name': owned(a) }" class="single">{{
                    owned(a) ? '我' : a.lease.user_name
                  }}</span>
                  <small v-if="a.unexpected_sessions" class="conflict">其他人在线</small>
                  <small v-else>{{
                    a.sessions_known === false
                      ? '使用人未知'
                      : a.people.length
                        ? a.people.length + ' 人在线'
                        : '暂无连接'
                  }}</small>
                </span>
              </button>
              <button
                v-else-if="a.sessions_known === false && a.status !== 'offline'"
                class="sub"
                @click="show('details', a)"
              >
                使用人未知
              </button>
              <button
                v-else-if="a.people.length"
                class="person holder"
                :title="peopleSummary(a)"
                @click="show('details', a)"
              >
                <span class="avatars">
                  <span
                    v-for="(s, i) in a.people.slice(0, 2)"
                    :key="i"
                    class="avatar"
                    :class="s.mine ? 'main-face' : avatarType(sessionName(s))"
                    >{{ sessionName(s)[0] }}</span
                  >
                </span>
                <span class="holder-name">
                  <span class="single" :class="{ 'own-name': sharing(a) }">{{
                    a.people.slice(0, 2).map(who).join('、')
                  }}</span>
                  <small>{{ a.people.length }} 人在线</small>
                </span>
              </button>
              <span v-else class="dash">—</span>
            </td>
            <td class="time-col" data-label="独占剩余">
              <div
                class="remaining code"
                v-if="a.status === 'busy'"
                :class="{ urgent: remaining(a) < 900 }"
                :title="'到期 ' + stamp(a.lease.expires_at)"
              >
                <Clock3 />{{ countdown(remaining(a)) }}
              </div>
              <span v-else class="dash">—</span>
            </td>
            <td class="ops-col">
              <div class="actions">
                <template v-if="a.status === 'busy' && owned(a)">
                  <button class="btn compact connect" v-bind="hostAttrs(a)" @click="show('connect', a)"><Terminal />连接</button>
                  <button v-if="a.lease.can_extend" class="link" v-bind="hostAttrs(a)" @click="show('extend', a)">续期</button>
                  <button class="link danger-text" @click="show('release', a)">释放</button>
                </template>
                <template v-else-if="canShare(a)">
                  <button class="btn primary compact" v-bind="hostAttrs(a)" @click="show('connect', a)">
                    <Terminal />连接
                  </button>
                  <button class="btn compact" v-bind="hostAttrs(a)" @click="show('claim', a)">申请独占</button>
                </template>
                <template v-else-if="a.status === 'waiting'">
                  <button
                    v-if="position(a)"
                    class="btn compact queued"
                    @click="show('cancel', a)"
                    title="点击取消排队"
                  >
                    排队第 {{ position(a) }} 位
                  </button>
                  <button v-else class="btn compact" v-bind="hostAttrs(a)" @click="show('queue', a)">等待独占</button>
                  <span class="qcount" v-if="!position(a)" :title="a.queue.length + ' 人排队'"
                    ><UsersRound /> {{ a.queue.length }}</span
                  >
                </template>
                <button
                  v-else-if="position(a)"
                  class="btn compact queued"
                  @click="show('cancel', a)"
                  title="点击取消排队"
                >
                  排队第 {{ position(a) }} 位
                </button>
                <template v-else-if="a.status === 'busy'">
                  <button class="btn compact" v-bind="hostAttrs(a)" @click="show('queue', a)">加入排队</button>
                  <span class="qcount" v-if="a.queue.length" :title="a.queue.length + ' 人排队'"
                    ><UsersRound /> {{ a.queue.length }}</span
                  >
                </template>
                <span v-else class="sub"
                  ><span v-if="a.status === 'offline'">暂不可用</span><span v-else>等待确认</span></span
                >
                <button
                  class="icon more"
                  :aria-label="a.name + ' 详情与更多操作'"
                  title="详情与更多操作"
                  @click="show('details', a)"
                >
                  <MoreHorizontal />
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="!ready" class="empty"><LoaderCircle class="spin" />正在获取服务器状态</div>
    <div v-else-if="!rows.length" class="empty">
      <Server /><b>{{
        !assets.length
          ? '还没有接入服务器'
          : search || group !== '' || healthFilter
            ? '未找到符合条件的服务器'
            : mine
              ? {
                  all: '暂无共享连接、独占或排队',
                  mine: '暂无独占中的服务器',
                  connected: '暂无共享连接',
                  queue: '暂无排队中的服务器',
                }[filter]
              : '当前没有符合条件的服务器'
      }}</b>
      <button class="link" v-if="search || group !== '' || healthFilter || (!mine && filter !== 'all')" @click="clear">
        清除筛选
      </button>
      <button class="link" v-else-if="mine" @click="emit('navigate', 'pool')">
        前往服务器池 <ArrowRight />
      </button>
      <span v-else class="sub">{{
        user.is_admin ? '请检查资产读取权限和资产白名单，再点击同步资产。' : '请联系管理员同步资产。'
      }}</span>
    </div>
    <div class="pagination" v-if="rows.length">
      <span>共 {{ rows.length }} 台服务器</span>
      <div class="select mini">
        <select v-model.number="perPage" aria-label="每页数量">
          <option v-for="n in [10, 20, 50]" :key="n" :value="n">{{ n }} 条 / 页</option></select
        ><ChevronDown />
      </div>
      <div class="pages push">
        <button class="icon" @click="move(index - 1)" :disabled="index === 1" aria-label="上一页">
          <ChevronLeft />
        </button>
        <button class="icon" v-for="n in pages" :key="n" @click="move(n)" :class="{ picked: index === n }">
          {{ n }}
        </button>
        <button class="icon" @click="move(index + 1)" :disabled="index === totalPages" aria-label="下一页">
          <ChevronRight />
        </button>
      </div>
    </div>
  </section>
</template>
<style scoped>
.group-filter {
  width: 148px;
  min-width: 0;
}
.group-filter select {
  width: 100%;
  min-width: 0;
  text-overflow: ellipsis;
}
.edit-group {
  min-width: 0;
  max-width: 100%;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.edit-group svg {
  width: 13px;
  height: 13px;
  color: var(--light);
  flex-shrink: 0;
}
.edit-group:hover, .edit-group:hover svg {
  color: var(--blue);
}
@media (min-width: 691px) and (max-width: 1170px) {
  .toolbar {
    gap: 8px;
    padding: 16px;
  }
  .toolbar .search {
    min-width: 0;
    width: 220px;
    flex: 1;
  }
  .toolbar .select, .toolbar select {
    min-width: 0;
    width: 124px;
  }
  .toolbar select {
    padding-left: 10px;
    padding-right: 29px;
  }
  .toolbar .select > svg {
    right: 9px;
  }
}
@media (min-width: 691px) and (max-width: 790px) {
  .toolbar .search {
    flex: 1 1 100%;
  }
  .toolbar .select, .toolbar select {
    flex: 1;
    width: 100%;
  }
}
@media (max-width: 690px) {
  .batch-group {
    flex: 1 1 auto;
    justify-content: center;
  }
}
</style>
