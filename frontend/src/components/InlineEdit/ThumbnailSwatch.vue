<template>
	<button
		type="button"
		class="grid size-8 shrink-0 place-items-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
		:aria-label="__('{0} thumbnail').format(color)"
		:aria-pressed="picked"
		@click="emit('pick', color)"
	>
		<span
			class="grid size-6 place-items-center rounded-full"
			:class="COURSE_SWATCHES[color]"
		>
			<span
				v-if="picked"
				class="size-2 rounded-full bg-surface-base"
				aria-hidden="true"
			/>
		</span>
	</button>
</template>

<script setup lang="ts">
import { COURSE_SWATCHES } from '@/utils/courseTints'

/** One course thumbnail colour; the picked one carries a white dot. */
defineProps<{ color: string; picked: boolean }>()

const emit = defineEmits<{ pick: [color: string] }>()
</script>
