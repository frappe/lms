<template>
	<div class="grid grid-cols-2 gap-2">
		<TimePicker
			v-model="start"
			variant="outline"
			:format="timeDisplayFormat"
			:interval="15"
			:max="end ? toHHMM(end) || undefined : undefined"
			:placeholder="__('Start')"
			:aria-label="startLabel || __('Start time')"
		>
			<template #prefix>
				<span
					class="lucide-sunrise size-4 text-ink-gray-5"
					aria-hidden="true"
				/>
			</template>
		</TimePicker>
		<TimePicker
			v-model="end"
			variant="outline"
			:format="timeDisplayFormat"
			:interval="15"
			:min="start ? toHHMM(start) || undefined : undefined"
			:placeholder="__('End')"
			:aria-label="endLabel || __('End time')"
		>
			<template #prefix>
				<span class="lucide-sunset size-4 text-ink-gray-5" aria-hidden="true" />
			</template>
		</TimePicker>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { TimePicker } from 'frappe-ui'
import { getTimeDisplayFormat, toHHMM } from '@/utils/timeFormat'

/** A start and end time; each bounds the other, so the range cannot end before it starts. */
defineProps<{ startLabel?: string; endLabel?: string }>()
const start = defineModel<string | null | undefined>('start')
const end = defineModel<string | null | undefined>('end')

const timeDisplayFormat = computed(() => getTimeDisplayFormat())
</script>
