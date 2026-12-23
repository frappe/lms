<template>
	<Badge data-testid="quiz-timer" size="sm" :theme="theme">
		<template #prefix>
			<span class="lucide-timer size-3" />
		</template>
		{{ label }}
	</Badge>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Badge } from 'frappe-ui'

const props = defineProps<{ seconds: number; durationMinutes: number }>()

const label = computed(() => {
	const pad = (value: number) => String(value).padStart(2, '0')
	const hours = Math.floor(props.seconds / 3600)
	const minutes = pad(Math.floor((props.seconds % 3600) / 60))
	const seconds = pad(props.seconds % 60)
	return hours ? `${pad(hours)}:${minutes}:${seconds}` : `${minutes}:${seconds}`
})

// frappe-ui 1.0 has no orange Badge theme; amber is the warning tone.
const theme = computed<'red' | 'amber' | 'gray'>(() => {
	const share = props.seconds / (props.durationMinutes * 60)
	if (share <= 0.1) return 'red'
	return share <= 0.25 ? 'amber' : 'gray'
})
</script>
