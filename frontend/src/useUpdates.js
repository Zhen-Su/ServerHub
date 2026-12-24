import { onMounted, onUnmounted, ref, watch } from 'vue'
import { apiRoot } from './api'

// The stream contains no dashboard data. Re-read the authenticated view
// after each change and on every reconnect, including a missed event.
export function useUpdates(user, refresh, expire) {
  const connected = ref(false)
  let source, retry, watchdog, fallback
  let retryDelay = 3000

  function close() {
    clearTimeout(retry)
    clearTimeout(watchdog)
    source?.close()
    source = null
    connected.value = false
  }
  function retryLater() {
    const wasConnected = connected.value
    close()
    if (wasConnected) refresh()
    retry = setTimeout(connect, retryDelay)
    retryDelay = Math.min(retryDelay * 2, 30000)
  }
  function connect() {
    if (!user.value || document.hidden || source || !window.EventSource) return
    const events = new EventSource(apiRoot + '/events')
    source = events
    function armWatchdog() {
      clearTimeout(watchdog)
      watchdog = setTimeout(retryLater, 35000)
    }
    armWatchdog()
    events.onmessage = ({ data }) => {
      if (events !== source) return
      armWatchdog()
      retryDelay = 3000
      connected.value = true
      if (data === 'refresh') refresh()
    }
    events.addEventListener('expired', () => {
      if (events !== source) return
      close()
      expire()
    })
    events.onerror = () => {
      if (events === source) retryLater()
    }
  }
  function visible() {
    if (document.hidden) close()
    else {
      connect()
      refresh()
    }
  }
  watch(
    () => user.value?.id,
    () => {
      close()
      retryDelay = 3000
      connect()
    },
  )
  function scheduleFallback() {
    clearInterval(fallback)
    fallback = setInterval(() => {
      if (user.value && !document.hidden) refresh()
    }, connected.value ? 45000 : 12000)
  }
  watch(connected, scheduleFallback)
  onMounted(() => {
    document.addEventListener('visibilitychange', visible)
    scheduleFallback()
  })
  onUnmounted(() => {
    document.removeEventListener('visibilitychange', visible)
    close()
    clearInterval(fallback)
  })
  return connected
}
