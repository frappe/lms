<template>
	<!-- What taking the quiz involves, as one row of facts the learner reads at a glance. -->
	<ul class="flex flex-wrap gap-2">
		<li
			v-for="fact in facts"
			:key="fact.icon"
			class="flex items-center gap-2 rounded-full bg-surface-gray-2 px-3 py-1.5 text-p-sm text-ink-gray-8"
		>
			<span
				:class="fact.icon"
				class="size-4 text-ink-gray-6"
				aria-hidden="true"
			/>
			<Skeleton v-if="fact.loading" class="h-3.5 w-16 rounded-4" />
			<span v-else>{{ fact.label }}</span>
		</li>
	</ul>
</template>

<script setup lang="ts">
import { Skeleton } from 'frappe-ui'
import { computed } from 'vue'

// The learner card counts down attempts left; the editor preview has no
// learner, so it shows the quiz's configured maximum instead.
const props = defineProps<{
	questions: number
	duration?: number
	passingPercentage?: number
	attemptsLeft?: number | null
	maxAttempts?: number | null
	// The learner's attempts are still loading, so their count is not known yet.
	attemptsLoading?: boolean
}>()

const attemptsValue = computed(() => {
	if (props.maxAttempts)
		return props.maxAttempts === 1
			? __('1 attempt')
			: __('{0} attempts').format(props.maxAttempts)
	if (props.attemptsLeft != null) {
		return props.attemptsLeft === 1
			? __('1 attempt left')
			: __('{0} attempts left').format(props.attemptsLeft)
	}
	return __('Unlimited attempts')
})

const facts = computed(
	() =>
		[
			{
				icon: 'lucide-circle-help',
				label:
					props.questions === 1
						? __('1 question')
						: __('{0} questions').format(props.questions),
			},
			{
				icon: 'lucide-clock',
				label: props.duration
					? __('{0} min').format(props.duration)
					: __('No time limit'),
			},
			props.questions
				? {
						icon: 'lucide-target',
						label: __('Pass mark {0}%').format(props.passingPercentage || 0),
				  }
				: null,
			{
				icon: 'lucide-repeat',
				label: attemptsValue.value,
				loading: props.attemptsLoading,
			},
		].filter(Boolean) as { icon: string; label: string; loading?: boolean }[]
)
</script>
