<script setup>
import { computed, onMounted, ref } from 'vue'
import { LoaderCircle, Search, TriangleAlert } from 'lucide-vue-next'
import Dialog from './Dialog.vue'
import { api } from './api'

const props = defineProps({ member: Object })
const emit = defineEmits(['close', 'changed'])
const assets = ref(null)
const search = ref('')
const selected = ref(null)
const busy = ref(false)
const error = ref('')
const rows = computed(() => {
  const text = search.value.trim().toLowerCase()
  return assets.value?.filter(a => (a.name + ' ' + a.ip).toLowerCase().includes(text))
})

async function load(asset = null) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  const path = '/users/' + props.member.id + '/access'
  try {
    const data = asset
      ? await api(path, 'PATCH', { asset_id: asset.id, allowed: !asset.allowed })
      : await api(path)
    assets.value = data.assets
    selected.value = null
    if (asset) emit('changed')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
onMounted(() => load())
</script>

<template>
  <Dialog title="服务器权限" :locked="busy" @close="emit('close')">
    <p class="member"><strong>{{ member.name }}</strong> · {{ member.username }}</p>
    <template v-if="selected">
      <p>确认收回该成员对 <strong>{{ selected.name }}</strong>（{{ selected.ip }}）的访问权限？</p>
      <div class="notice warning"><TriangleAlert />该成员在此服务器上的 SSH 连接将被断开，排队和独占也会取消。</div>
    </template>
    <template v-else-if="assets">
      <div class="control">
        <Search /><input v-model="search" type="search" placeholder="搜索名称或 IP" aria-label="筛选服务器" />
      </div>
      <p v-if="assets.some(a => a.allowed && !a.effective)" class="sub">
        授权未生效时，请检查成员状态、服务器和 SSH 账号的授权。
      </p>
      <div class="servers">
        <div v-for="asset in rows" :key="asset.id" class="row">
          <span class="caption">
            <strong>{{ asset.name }}</strong>
            <span class="sub">{{ asset.ip }}</span>
          </span>
          <span class="badge" :class="asset.effective ? 'free' : 'offline'">
            {{ !asset.allowed ? '已收回' : asset.effective ? '已授权' : '授权未生效' }}
          </span>
          <button v-if="asset.allowed" class="link danger-text" :disabled="busy"
            @click="selected = asset; error = ''">收回</button>
          <button v-else class="link" :disabled="busy" @click="load(asset)">授权</button>
        </div>
        <p v-if="!rows.length" class="sub">{{ assets.length ? '未找到符合条件的服务器' : '服务器池为空' }}</p>
      </div>
    </template>
    <p v-else-if="busy" role="status">正在获取权限…</p>
    <p v-if="error" class="danger-text" role="alert">{{ error }}</p>
    <footer v-if="selected">
      <button class="btn" :disabled="busy" @click="selected = null; error = ''">取消</button>
      <button class="btn danger" :disabled="busy" @click="load(selected)">
        <LoaderCircle v-if="busy" class="spin" />确认收回
      </button>
    </footer>
    <footer v-else>
      <button v-if="error" class="btn" :disabled="busy" @click="load()">重新获取</button>
      <button class="btn" :disabled="busy" @click="emit('close')">关闭</button>
    </footer>
  </Dialog>
</template>

<style scoped>
.member { margin: 0 0 14px; }
.servers {
  margin-top: 14px;
  max-height: min(42dvh, 350px);
  overflow-y: auto;
  border: 1px solid var(--line);
  border-radius: 10px;
}
.row, .servers p { padding: 11px 12px; }
.row {
  display: grid;
  align-items: center;
  gap: 12px;
  grid-template-columns: 1fr auto auto;
}
.row + .row { border-top: 1px solid var(--line); }
.caption { display: grid; min-width: 0; gap: 3px; }
.caption, p { overflow-wrap: anywhere; }
p.danger-text { margin-top: 10px; }
</style>
