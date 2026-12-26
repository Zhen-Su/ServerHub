export const apiRoot = '/api/v1/serverhub'
// Cookies share a domain across ports. The isolated SSO preview uses its own pair.
let csrfName = 'sh_csrf'

export function readSsoError() {
  const url = new URL(window.location.href)
  if (!url.searchParams.has('sso_error')) return ''
  const error = url.searchParams.get('sso_error')
  url.searchParams.delete('sso_error')
  window.history.replaceState(null, '', url)
  if (error === 'denied') return '此账号未获得访问权限，请联系管理员。'
  if (error === 'expired') return '认证请求已过期，请重新登录。'
  return '暂时无法完成统一认证，请稍后重试。'
}

export async function api(path, method = 'GET', data) {
  const options = {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { 'X-Requested-With': 'XMLHttpRequest', 'Content-Type': 'application/json' },
    signal: AbortSignal.timeout(45000),
  }
  // 在每次写操作前读取，登录时会轮换 CSRF 令牌。
  if (method !== 'GET') {
    const token = document.cookie.split(';').map(part => part.trim()).find(part => part.startsWith(csrfName + '='))
      ?.slice(csrfName.length + 1)
    if (token) options.headers['X-CSRFToken'] = token
  }
  if (data !== undefined) options.body = JSON.stringify(data)
  let res
  try {
    res = await fetch(apiRoot + path, options)
  } catch {
    throw new Error('暂时无法连接服务，请刷新确认最新状态')
  }
  const result = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) {
    const detail = result?.detail || Object.values(result ?? {}).find(Array.isArray)?.[0]
    const err = new Error(
      typeof detail === 'string'
        ? detail
        : res.status === 403
          ? '当前账号无权执行此操作，或登录状态已失效。'
          : res.status === 400 || res.status === 422
          ? '请检查填写的内容是否符合要求'
          : '服务暂时不可用，请稍后刷新',
    )
    err.status = res.status
    if (Array.isArray(result?.sessions)) err.sessions = result.sessions
    if (result?.sessions_at) err.sessions_at = result.sessions_at
    throw err
  }
  if (path === '/me') csrfName = result?.sso_mock ? 'sh_sso_csrf' : 'sh_csrf'
  return result
}
export function duration(m) {
  return (
    (m >= 60 ? Math.floor(m / 60) + ' 小时' : '') +
    (m % 60 ? (m >= 60 ? ' ' : '') + (m % 60) + ' 分钟' : '')
  )
}
const padded = (n) => String(n).padStart(2, '0')
export function stamp(value, date = true) {
  if (!value) return '—'
  const t = new Date(value)
  return (
    (date ? padded(t.getMonth() + 1) + '-' + padded(t.getDate()) + ' ' : '') +
    padded(t.getHours()) +
    ':' +
    padded(t.getMinutes())
  )
}
export function countdown(seconds) {
  const n = Math.max(0, Math.ceil(seconds))
  return [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60].map(padded).join(':')
}
export function avatarType(name = '') {
  return 'face' + (Array.from(name).reduce((x, y) => x + y.charCodeAt(0), 0) % 6)
}
export const states = {
  free: '空闲',
  shared: '共享中',
  waiting: '等待独占',
  busy: '独占中',
  unknown: '待核实',
  offline: '未同步',
  pending: '授权中',
  releasing: '回收中',
  error: '异常',
}

// A disconnected tab may retain the last successful dashboard snapshot.
export function currentHealth(health, now) {
  const checkedAt = Date.parse(health?.checked_at)
  if (Number.isFinite(checkedAt) && now - checkedAt <= 90_000) return health
  return {
    ...health,
    host: 'unknown',
    reason: Number.isFinite(checkedAt) ? 'stale' : health?.reason || 'pending',
  }
}
export function hostBlock(asset, now) {
  const { host } = currentHealth(asset?.health, now)
  if (host === 'online') return ''
  return host === 'offline' ? '主机离线，请在恢复在线后重试。' : '主机在线状态尚未确认，请稍后重试。'
}
export function assetState(asset) {
  if (asset.lease || asset.status === 'offline') return asset.status
  if (asset.queue.length || asset.status === 'waiting') return 'waiting'
  if (asset.sessions_known === false) return 'unknown'
  return asset.sessions?.length ? 'shared' : asset.status
}
export const canShare = (asset) =>
  !asset.lease && !asset.queue.length && ['free', 'shared', 'unknown'].includes(asset.status)
export const sharing = (asset) => !asset.lease && asset.sessions?.some((s) => s.mine)
export const sessionName = (s) => s.user_name || s.username || '未识别用户'
export function onlinePeople(sessions = []) {
  const people = new Map()
  for (const s of sessions) {
    // One connection account can have several terminals. Never merge by display name.
    const id = s.user_id ? 'id:' + s.user_id : s.username ? 'user:' + s.username : s
    if (!people.has(id)) people.set(id, s)
  }
  return [...people.values()].sort((a, b) => Number(b.mine) - Number(a.mine))
}
