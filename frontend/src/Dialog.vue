<script setup>
import { X } from 'lucide-vue-next'
import { onMounted, ref } from 'vue'
defineProps({ title: String, locked: Boolean })
const emit = defineEmits(['close'])
const box = ref()
onMounted(() => {
  box.value.showModal()
  box.value.querySelector('[autofocus]')?.focus()
})
</script>
<template>
  <dialog
    ref="box"
    aria-labelledby="modal-title"
    @cancel.prevent="!locked && emit('close')"
    @click.self="!locked && emit('close')"
  >
    <div class="dialog-body">
      <header>
        <h2 id="modal-title">{{ title }}</h2>
        <slot name="status" />
        <button class="icon" type="button" :disabled="locked" aria-label="关闭" @click="emit('close')">
          <X />
        </button>
      </header>
      <slot />
    </div>
  </dialog>
</template>
