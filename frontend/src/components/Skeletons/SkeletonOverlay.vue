<template>
	<div class="relative">
		<div :class="{ invisible: active }">
			<slot />
		</div>
		<div
			v-if="active"
			class="absolute inset-0 overflow-hidden"
			aria-hidden="true"
		>
			<slot name="skeleton" />
		</div>
	</div>
</template>
<script setup lang="ts">
/** Lays a skeleton over fields that are mounted but not filled yet, so the box keeps its height. */
defineProps<{ active: boolean }>()
</script>
