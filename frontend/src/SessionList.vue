<script setup>
import { computed } from 'vue'
import { avatarType, countdown, onlinePeople, sessionName, stamp } from './api'

const props = defineProps({ sessions: Array, now: Number })
const people = computed(() => onlinePeople(props.sessions))
function elapsed(start) {
  const since = Date.parse(start)
  return Number.isFinite(since) ? countdown(Math.floor((props.now - since) / 1000)) : '—'
}
</script>

<template>
  <div class="sessions">
    <div class="summary">
      <strong>在线人员</strong>
      <span class="sub">{{ people.length }} 人 · {{ sessions.length }} 个连接</span>
      <slot />
    </div>
    <ul v-if="sessions.length">
      <li v-for="(s, i) in sessions" :key="i">
        <div class="session-user">
          <span class="avatar" :class="s.mine ? 'main-face' : avatarType(sessionName(s))">{{
            sessionName(s)[0]
          }}</span>
          <div>
            <strong>{{ sessionName(s) }}<span v-if="s.mine" class="own-name">（我）</span></strong>
            <span v-if="s.username && s.username !== sessionName(s)" class="sub"> {{ s.username }}</span>
          </div>
          <span class="protocol" :title="'协议 ' + (s.protocol || '未知')">{{
            s.protocol?.toUpperCase() || '未知协议'
          }}</span>
        </div>
        <div class="session-meta">
          <span
            >登录账号 <b>{{ s.account || '未知' }}</b></span
          >
          <span
            >登录时间 <b>{{ stamp(s.started_at) }}</b></span
          >
          <span
            >时长 <b class="code">{{ elapsed(s.started_at) }}</b></span
          >
        </div>
      </li>
    </ul>
    <p v-else class="sub">暂无在线连接</p>
  </div>
</template>

<style scoped>
.sessions {
  margin-top: 18px;
}
.summary,
.session-user,
.session-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}
.summary {
  flex-wrap: wrap;
  margin-bottom: 10px;
}
ul {
  margin: 0;
  padding: 0;
  list-style: none;
  border: 1px solid var(--line);
  border-radius: 10px;
  max-height: min(320px, 42dvh);
  overflow-y: auto;
  overflow-wrap: anywhere;
}
li {
  padding: 12px 14px;
}
li + li {
  border-top: 1px solid var(--line);
}
.session-user {
  line-height: 1.5;
}
.session-user .sub {
  margin-left: 6px;
}
.protocol {
  margin-left: auto;
  background: var(--soft);
  color: var(--blue);
  font-size: 11px;
  padding: 3px 7px;
  border-radius: 5px;
  flex-shrink: 0;
  max-width: 35%;
}
.session-meta {
  margin-top: 8px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--light);
  gap: 6px 14px;
}
.session-meta b {
  font-weight: 500;
  color: var(--body);
}
</style>
