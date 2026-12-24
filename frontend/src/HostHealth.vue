<script setup>
import { computed } from 'vue'
import { currentHealth, stamp } from './api'

const props = defineProps({ health: Object, now: Number, details: Boolean })
const state = computed(() => currentHealth(props.health, props.now))
const hosts = { online: '在线', offline: '离线', unknown: '未知' }
const checked = computed(() => {
  const t = state.value.checked_at
  if (!Number.isFinite(Date.parse(t))) return '尚无检测记录'
  return '最近检测 ' + stamp(t) + ':' + String(new Date(t).getSeconds()).padStart(2, '0')
})
const note = computed(() => {
  const { host, reason } = state.value
  if (host === 'online') return ''
  if (host === 'offline') return '主机离线，暂时无法连接或申请独占。'
  if (reason === 'stale') return '检测结果已过期，等待更新。'
  if (reason === 'inactive') return '资产未启用或未同步，已暂停检测。'
  if (reason === 'unsupported') return '当前环境不支持连通性检测。'
  if (reason === 'dns') return '无法解析主机地址，暂时无法判断连通性。'
  if (reason === 'pending') return '正在等待首次检测。'
  return '暂时无法获取检测结果，请稍后查看。'
})
</script>

<template>
  <div :class="{ 'health-details': details }">
    <div class="host-health" :title="details ? undefined : [checked, note].filter(Boolean).join(' · ')">
      <span :class="['host', state.host]">
        <template v-if="details">主机</template>{{ hosts[state.host] }}
      </span>
    </div>
    <template v-if="details">
      <p class="checked">{{ checked }}</p>
      <p v-if="note">{{ note }}</p>
    </template>
  </div>
</template>

<style scoped>
.host-health {
  display: flex;
  white-space: nowrap;
}
.host {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 550;
  color: #62738a;
}
.host::before {
  content: '';
  height: 7px;
  width: 7px;
  background: currentColor;
  border-radius: 50%;
}
.host.online {
  color: #087d5f;
}
.host.offline {
  color: #c04643;
}
.health-details {
  padding: 13px 15px;
  background: var(--grey);
  border-radius: 10px;
  line-height: 1.55;
  margin: 0 0 18px;
  font-size: 13px;
}
.checked {
  color: var(--light);
  margin: 4px 0;
  font-size: 12px;
}
@media (max-width: 900px) {
  .host-health {
    justify-content: flex-end;
  }
  .health-details .host-health {
    justify-content: flex-start;
  }
}
</style>
