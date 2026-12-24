<script setup>
defineProps({ type: String })
</script>
<template>
  <svg class="stat-art" viewBox="0 0 126 90" fill="none" aria-hidden="true">
    <defs>
      <linearGradient :id="type + 'top'" x2="0.85" y2="1">
        <stop stop-color="white" />
        <stop offset="1" stop-color="currentColor" stop-opacity=".42" />
      </linearGradient>
      <linearGradient :id="type + 'front'" x2="0.2" y2="1">
        <stop stop-color="currentColor" stop-opacity=".43" />
        <stop offset="1" stop-color="currentColor" />
      </linearGradient>
    </defs>
    <g transform="translate(5 3)">
      <path d="m11 62 50-23 49 23-50 24z" fill="currentColor" opacity=".055" />
      <path d="m23 63 38-18 37 18-38 18z" fill="currentColor" opacity=".12" />
      <path
        d="m1 59 54 26 60-29M12 43l60 29 35-17M19 68l74-36M40 78l71-34"
        stroke="currentColor"
        opacity=".16"
        stroke-width=".8"
      />
      <g v-for="k in type === 'all' ? [28, 14, 0] : [20, 6]" :key="k" :transform="'translate(0 ' + k + ')'">
        <path d="M29 23 60 9 91 23v10L60 48 29 33z" fill="#fff" />
        <path d="M29 23 60 37v11L29 33z" :fill="'url(#' + type + 'front)'" />
        <path d="M60 37 91 23v10L60 48z" fill="currentColor" />
        <path
          d="M30 23 60 9 90 23 60 37Z"
          :fill="'url(#' + type + 'top)'"
          stroke="currentColor"
          stroke-opacity=".38"
        />
        <path d="m34 30 13 6" stroke="white" stroke-linecap="round" stroke-width="1.9" />
        <circle cx="55" cy="40" r="1.15" fill="white" />
        <path
          d="M67 38v2m4-4v2m4-4v2"
          stroke="#fff"
          stroke-opacity=".6"
          stroke-width="1.6"
          stroke-linecap="round"
        />
      </g>
      <g v-if="type !== 'all'" transform="translate(82 49)">
        <circle cy="2" r="17" fill="currentColor" opacity=".26" />
        <circle r="16" fill="currentColor" stroke="white" stroke-width="2.6" />
        <path
          v-if="type === 'free'"
          d="m-7 0 5 5 10-11"
          stroke-linecap="round"
          stroke-linejoin="round"
          stroke="white"
          stroke-width="3"
        />
        <g v-else-if="type === 'shared' || type === 'connected'" fill="white">
          <circle cx="-4" cy="-5" r="3.5" />
          <circle cx="5" cy="-4" r="3" />
          <path d="M-11 7V5a7 5 0 0 1 14 0v2zM5 7V5a8 7 0 0 0-2-5q8-1 8 6v1z" />
        </g>
        <g v-else-if="type === 'mine'" fill="white">
          <circle cy="-5" r="4" />
          <path d="M-8 8v-2a8 6 0 0 1 16 0v2z" />
        </g>
        <g v-else fill="none" stroke="white" stroke-width="2">
          <circle r="9" />
          <path d="M0-5v5l4 3" stroke-linecap="round" stroke-linejoin="round" />
        </g>
      </g>
    </g>
  </svg>
</template>
