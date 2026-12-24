<script setup>
import { computed, ref, watch } from 'vue'
import { Folder, LoaderCircle, Pencil, Plus, Trash2 } from 'lucide-vue-next'
import Dialog from './Dialog.vue'
import { api } from './api'

const props = defineProps({ groups: Array, assets: Array })
const emit = defineEmits(['close', 'changed'])
const newName = ref('')
const draft = ref('')
const action = ref(null)
const saving = ref(false)
const error = ref('')
const vFocus = { mounted: (input) => input.select() }

const rows = computed(() => {
  const counts = new Map()
  for (const asset of props.assets) {
    const id = asset.group_id ?? null
    counts.set(id, (counts.get(id) || 0) + 1)
  }
  return [{ id: null, name: '默认分组' }, ...props.groups].map((g) => ({
    ...g,
    count: counts.get(g.id) || 0,
  }))
})

function select(group, mode) {
  action.value = group ? { id: group.id, mode } : null
  draft.value = group?.name ?? ''
  error.value = ''
}

watch(
  () => props.groups,
  (groups) => {
    if (action.value && !groups.some((g) => g.id === action.value.id)) select(null)
  },
)

async function save() {
  if (saving.value) return
  const current = action.value
  const name = (current ? draft.value : newName.value).trim()
  const removing = current?.mode === 'delete'
  if (!removing && !name) return
  error.value = ''
  saving.value = true
  try {
    if (!current) {
      await api('/groups', 'POST', { name })
      newName.value = ''
    } else if (removing) {
      await api('/groups/' + current.id, 'DELETE')
    } else {
      await api('/groups/' + current.id, 'PATCH', { name })
    }
    select(null)
    emit('changed', !current ? '已新增分组' : removing ? '已删除分组' : '已重命名分组')
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog title="管理分组" :locked="saving" @close="emit('close')">
    <form class="group-line" @submit.prevent="!action && save()">
      <input
        v-model="newName"
        aria-label="新分组名称"
        placeholder="输入新分组名称"
        maxlength="48"
        autofocus
        required
        :disabled="saving || !!action"
      />
      <button class="btn primary" :disabled="saving || !!action || !newName.trim()">
        <LoaderCircle v-if="saving && !action" class="spin" /><Plus v-else />新增
      </button>
    </form>
    <p v-if="error && !action" class="danger-text fine" role="alert">{{ error }}</p>
    <ul class="groups" aria-label="资源组列表">
      <li v-for="group in rows" :key="group.id ?? 'default'">
        <template v-if="action && action.id === group.id">
          <form @submit.prevent="save" @keydown.esc.prevent.stop="!saving && select(null)">
            <p v-if="action.mode === 'delete'" class="confirm">
              确认删除「{{ group.name }}」？组内服务器会保留并移至默认分组。
            </p>
            <div class="group-line">
              <input
                v-if="action.mode === 'rename'"
                v-model="draft"
                v-focus
                aria-label="修改分组名称"
                maxlength="48"
                required
                :disabled="saving"
              />
              <button type="button" class="btn" :disabled="saving" @click="select(null)">取消</button>
              <button v-if="action.mode === 'delete'" class="btn danger" :disabled="saving">确认删除</button>
              <button v-else class="btn primary" :disabled="saving || !draft.trim() || draft.trim() === group.name">
                保存
              </button>
            </div>
          </form>
          <p v-if="error" class="danger-text fine" role="alert">{{ error }}</p>
        </template>
        <div v-else class="group-line">
          <Folder class="folder" aria-hidden="true" />
          <span class="group-name">{{ group.name }}</span>
          <span class="sub">{{ group.count }} 台</span>
          <div v-if="group.id" class="group-actions">
            <button
              class="icon"
              :aria-label="'重命名分组 ' + group.name"
              title="重命名"
              :disabled="saving"
              @click="select(group, 'rename')"
            >
              <Pencil />
            </button>
            <button
              class="icon remove"
              :aria-label="'删除分组 ' + group.name"
              title="删除"
              :disabled="saving"
              @click="select(group, 'delete')"
            >
              <Trash2 />
            </button>
          </div>
          <span v-else class="group-actions sub">系统默认</span>
        </div>
      </li>
    </ul>
  </Dialog>
</template>

<style scoped>
.groups {
  list-style: none;
  max-height: 50dvh;
  overflow: auto;
  margin: 18px -4px -8px;
  padding: 0 4px;
}
.groups li {
  padding: 10px 0;
  border-top: 1px solid var(--line);
}
.group-line,
.group-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.group-line {
  min-height: 31px;
}
.group-actions {
  flex: 0 0 66px;
  gap: 4px;
}
.group-line .sub {
  white-space: nowrap;
}
.folder {
  color: var(--blue);
}
.group-name {
  color: var(--ink);
  flex: 1;
  overflow-wrap: anywhere;
}
.remove:hover:not(:disabled) {
  background: #fff1f2;
  color: var(--red);
}
.confirm {
  line-height: 1.7;
  margin-bottom: 10px;
  overflow-wrap: anywhere;
}
</style>
