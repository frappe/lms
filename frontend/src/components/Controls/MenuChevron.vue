<template>
	<!-- Moves like the chevron on frappe-ui's Combobox. -->
	<span
		class="lucide-chevron-down size-4 text-ink-gray-5 transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none"
		:class="{ 'rotate-180': open }"
		aria-hidden="true"
	/>
</template>
<script setup lang="ts">
/** The arrow on a button that opens a menu. */
defineProps<{ open: boolean }>()
</script>
