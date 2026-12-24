<script setup>
import { ref, computed } from 'vue'
import { ChevronDown, Info, LoaderCircle } from 'lucide-vue-next'
import Dialog from './Dialog.vue'
import { api } from './api'

const props = defineProps({ account: String, groups: Array })
const groupId = ref(null)
const validGroup = computed(() => props.groups.some((g) => g.id === groupId.value))
const emit = defineEmits(['close', 'done'])
const importing = ref(false),
  list = ref([]),
  selected = ref('')
const form = ref({ name: '', address: '', port: 22, password: '' })
const saving = ref(false),
  reading = ref(false),
  error = ref('')
const host = computed(() => list.value.find((a) => a.id === selected.value))

async function choose(importExisting) {
  if (reading.value || saving.value) return
  error.value = ''
  importing.value = importExisting
  form.value.password = ''
  if (!importExisting) return
  reading.value = true
  selected.value = ''
  try {
    list.value = await api('/inventory')
  } catch (e) {
    error.value = e.message
  } finally {
    reading.value = false
  }
}
async function submit() {
  if (saving.value || reading.value) return
  error.value = ''
  saving.value = true
  try {
    const { name, address, port, password } = form.value
    const payload = importing.value
      ? { asset_id: selected.value }
      : {
          name: name.trim(),
          address: address.trim(),
          port,
          password,
        }
    if (!validGroup.value) return
    const result = await api('/inventory', 'POST', { ...payload, group_id: groupId.value })
    emit('done', '已接入 ' + result.name)
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
    form.value.password = ''
  }
}
</script>
<template>
  <Dialog title="接入服务器" :locked="saving" @close="emit('close')">
    <form @submit.prevent="submit">
      <div class="choice">
        <button type="button" :aria-pressed="!importing" @click="choose(false)">新增 Linux 主机</button>
        <button type="button" :aria-pressed="importing" @click="choose(true)">导入已有服务器</button>
      </div>
      <template v-if="importing">
        <label for="candidate" class="label">可导入的 SSH 服务器</label>
        <div class="select full-select">
          <select id="candidate" v-model="selected" required>
            <option disabled value="">
              {{ reading ? '正在获取…' : list.length ? '请选择服务器' : '暂无可导入的服务器' }}
            </option>
            <option v-for="a in list" :key="a.id" :value="a.id">{{ a.name }} · {{ a.ip }}</option>
          </select>
        </div>
        <p class="sub fine" v-if="host">
          {{ host.os }} · 沿用已托管的 {{ account }} 账号
        </p>
      </template>
      <template v-else>
        <label class="label" for="server-name">服务器名称</label>
        <input
          id="server-name"
          v-model="form.name"
          required
          maxlength="100"
          autofocus
          placeholder="例如 dev-api-01"
        />
        <div class="server-fields">
          <div>
            <label class="label" for="server-address">IP 或主机名</label>
            <input
              id="server-address"
              v-model="form.address"
              required
              autocomplete="off"
              maxlength="253"
              placeholder="例如 10.0.0.12"
            />
          </div>
          <div>
            <label class="label" for="server-port">SSH 端口</label>
            <input id="server-port" v-model.number="form.port" required type="number" min="1" max="65535" />
          </div>
        </div>
        <label for="server-secret" class="label">现有 {{ account }} 账号密码</label>
        <input
          id="server-secret"
          type="password"
          v-model="form.password"
          required
          maxlength="1024"
          autocomplete="new-password"
          placeholder="输入该主机的登录密码"
        />
        <p class="sub fine">
          主机密码由连接服务托管，ServerHub 不保存或修改主机密码。请确保 SSH 网关能访问该地址。
        </p>
      </template>
      <label for="register-group" class="label">资源组</label>
      <div class="select full-select">
        <select id="register-group" v-model="groupId" :disabled="saving">
          <option v-for="g in groups" :key="g.id ?? 'default'" :value="g.id">{{ g.name }}</option>
        </select>
        <ChevronDown />
      </div>
      <p v-if="!validGroup" class="danger-text">分组已删除，请重新选择。</p>
      <p class="notice">
        <Info />接入后，所有启用的成员均可申请独占并以 {{ account }} 身份连接。
      </p>
      <p v-if="error" class="danger-text" role="alert">{{ error }}</p>
      <footer>
        <button type="button" class="btn" :disabled="saving" @click="emit('close')">取消</button>
        <button class="btn primary" :disabled="saving || reading || !validGroup || (importing && !host)">
          <LoaderCircle v-if="saving" class="spin" />{{ saving ? '正在接入…' : '确认接入' }}
        </button>
      </footer>
    </form>
  </Dialog>
</template>
<style scoped>
.server-fields {
  display: flex;
  gap: 14px;
}
.server-fields div:first-child {
  flex: 1;
  min-width: 0;
}
.server-fields div:nth-child(2) {
  width: 100px;
}
.full-select,
.full-select select {
  width: 100%;
}
</style>
