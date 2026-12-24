<script setup>
import { computed, ref } from 'vue'
import { ChevronDown, LoaderCircle, Search } from 'lucide-vue-next'
import Dialog from './Dialog.vue'
import { api } from './api'

const props = defineProps({ groups: Array, assets: Array, singleId: String })
const emit = defineEmits(['close', 'done', 'manage'])
const single = computed(() => props.assets.find((a) => a.id === props.singleId))
const selected = ref(props.singleId ? [props.singleId] : [])
const target = ref(single.value?.group_id ?? (props.singleId ? null : ''))
const search = ref('')
const saving = ref(false)
const error = ref('')
const rows = computed(() => {
  const term = search.value.trim().toLowerCase()
  return props.assets.filter((a) => [a.name, a.ip, a.group].join(' ').toLowerCase().includes(term))
})
const picked = computed(() => new Set(selected.value))
const checkedCount = computed(() => rows.value.filter((a) => picked.value.has(a.id)).length)
const chosen = computed(() => props.assets.filter((a) => picked.value.has(a.id)))
const missing = computed(() => chosen.value.length !== selected.value.length)
const destination = computed(() => props.groups.find((g) => g.id === target.value))
const canMove = computed(() => !saving.value && !missing.value && destination.value &&
  chosen.value.some((a) => a.group_id !== target.value))

function checkRows(checked) {
  const ids = new Set(selected.value)
  for (const row of rows.value) {
    if (checked) ids.add(row.id)
    else ids.delete(row.id)
  }
  selected.value = [...ids]
}

async function submit() {
  if (!canMove.value) return
  saving.value = true
  error.value = ''
  try {
    const { changed } = await api('/groups/assign', 'POST', {
      group_id: target.value, asset_ids: selected.value,
    })
    emit('done', changed ? '已更新 ' + changed + ' 台服务器的分组' : '服务器已在该分组')
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog :title="singleId ? '调整分组' : '批量分组'" :locked="saving" @close="emit('close')">
    <template v-if="groups.length === 1 && !saving">
      <p class="desc">目前只有默认分组。新增分组后，就可以将服务器移入其中。</p>
      <footer>
        <button type="button" class="btn" @click="emit('close')">取消</button>
        <button type="button" class="btn primary" @click="emit('manage')">管理分组</button>
      </footer>
    </template>
    <form v-else @submit.prevent="submit">
      <div v-if="singleId" class="summary">
        <template v-if="single">
          <strong>{{ single.name }}</strong>
          <span class="sub">{{ single.ip }} · {{ single.group }}</span>
        </template>
      </div>
      <template v-else>
        <div class="control">
          <Search /><input autofocus v-model="search" type="search" placeholder="搜索名称、IP 或资源组" aria-label="筛选服务器" />
        </div>
        <div class="selection">
          <label>
            <input type="checkbox" :checked="!!rows.length && checkedCount === rows.length"
              :indeterminate="checkedCount > 0 && checkedCount < rows.length"
              :disabled="saving || !rows.length" @change="checkRows($event.target.checked)" />
            {{ search.trim() ? '全选搜索结果' : '全选' }}
          </label>
          <span class="sub">已选 {{ selected.length }} 台</span>
          <button v-if="selected.length" type="button" class="link" :disabled="saving" @click="selected = []">清空</button>
        </div>
        <div class="servers">
          <label v-for="a in rows" :key="a.id">
            <input type="checkbox" v-model="selected" :value="a.id" :disabled="saving" :aria-label="a.name" />
            <span class="caption"><strong>{{ a.name }}</strong><span class="sub">{{ a.ip }}</span></span>
            <span class="single sub" :title="a.group">{{ a.group }}</span>
          </label>
          <p v-if="!rows.length" class="sub">未找到符合条件的服务器</p>
        </div>
      </template>
      <label class="label" for="group-destination">移至资源组</label>
      <div class="select">
        <select id="group-destination" v-model="target" :disabled="saving">
          <option value="" disabled>请选择资源组</option>
          <option v-for="g in groups" :key="g.id ?? 'default'" :value="g.id">{{ g.name }}</option>
        </select>
        <ChevronDown />
      </div>
      <p v-if="missing" class="danger-text" role="alert">所选服务器已移出服务器池，请重新选择。</p>
      <p v-else-if="target !== '' && !destination" class="danger-text" role="alert">分组已删除，请重新选择。</p>
      <p v-else-if="error" class="danger-text" role="alert">{{ error }}</p>
      <footer>
        <button type="button" class="btn" :disabled="saving" @click="emit('close')">取消</button>
        <button class="btn primary" :disabled="!canMove">
          <LoaderCircle v-if="saving" class="spin" />确认移动
        </button>
      </footer>
    </form>
  </Dialog>
</template>

<style scoped>
.summary, .caption {
  display: grid;
  gap: 4px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.selection, label:not(.label) {
  display: flex;
  align-items: center;
  gap: 9px;
}
.selection {
  padding: 14px 1px 10px;
}
.selection .sub, .servers .single {
  margin-left: auto;
}
label:not(.label) {
  cursor: pointer;
}
input[type='checkbox'] {
  width: 16px;
  height: 16px;
  margin: 0;
  flex: none;
  accent-color: var(--blue);
}
.servers {
  max-height: min(36dvh, 300px);
  overflow-y: auto;
  border: 1px solid var(--line);
  border-radius: 10px;
}
.servers label, .servers p {
  padding: 11px 12px;
}
.servers label + label {
  border-top: 1px solid var(--line);
}
.servers label:hover, .servers label:has(:checked) {
  background: var(--soft);
}
.servers .single {
  max-width: 38%;
}
select {
  width: 100%;
  text-overflow: ellipsis;
}
</style>
