<template>
	<section class="flex flex-col gap-3">
		<div class="flex items-baseline justify-between gap-4">
			<h2 class="text-base font-semibold text-ink-gray-9">
				{{ __('Your attempts') }}
			</h2>
			<span v-if="best" class="text-sm text-ink-gray-6">
				{{ __('Best score {0}').format(best.percentage) }}
			</span>
		</div>
		<ResponsiveListView
			:columns="columns"
			:rows="rows"
			row-key="name"
			title-key="attempt"
			:options="{ selectable: false, showTooltip: false }"
		>
			<template #cell="{ column, row, value }">
				<span v-if="column.key === 'attempt'" class="flex items-center gap-1.5">
					<span class="font-medium">{{ value }}</span>
					<Badge v-if="row.isBest" variant="outline" theme="green" size="sm">
						{{ __('Best') }}
					</Badge>
				</span>
				<Badge
					v-else-if="column.key === 'result'"
					:theme="row.passed ? 'green' : 'red'"
					size="sm"
				>
					{{ row.passed ? __('Passed') : __('Not passed') }}
				</Badge>
				<span
					v-else-if="column.key === 'submitted'"
					class="text-sm text-ink-gray-6"
					:title="row.submittedOn"
				>
					{{ value }}
				</span>
				<span v-else>{{ value }}</span>
			</template>
		</ResponsiveListView>
	</section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Badge } from 'frappe-ui'
import ResponsiveListView from '@/components/ResponsiveListView.vue'
import { serverTime } from '@/utils/dayjs'
import { getDateFormat, timeAgo } from '@/utils/format'
import type { QuizAttempt } from '@/types/quiz'

// Newest first, as the quiz loads them. passMark is the quiz's current one,
// which lesson completion checks too, so the badge never disagrees with it.
// gradedLater: an instructor sets the scores, so there is no result or best
// attempt to show.
const props = defineProps<{
	attempts: QuizAttempt[]
	passMark?: number
	gradedLater?: boolean
}>()

const passMarkOf = (attempt: QuizAttempt) =>
	props.passMark ?? attempt.passing_percentage

const rows = computed(() => {
	const total = props.attempts.length
	const bestName =
		total > 1 && !props.gradedLater
			? bestAttempt(props.attempts)?.name
			: undefined
	return props.attempts.map((attempt, index) => ({
		name: attempt.name,
		attempt: `#${total - index}`,
		score: `${attempt.score} / ${attempt.score_out_of}`,
		percentage: `${attempt.percentage}%`,
		passed: attempt.percentage >= passMarkOf(attempt),
		submitted: timeAgo(attempt.creation),
		submittedOn: serverTime(attempt.creation).format(
			`${getDateFormat()} HH:mm`
		),
		isBest: attempt.name === bestName,
	}))
})

// A single attempt is trivially the best, so the summary waits for a second.
const best = computed(() =>
	rows.value.length > 1 ? rows.value.find((row) => row.isBest) : undefined
)

// Without a pass mark every attempt would read Passed, and an ungraded one
// Not passed, so the column goes.
const columns = computed(() =>
	[
		{ label: __('Attempt'), key: 'attempt', width: 1.2 },
		{ label: __('Score'), key: 'score', align: 'right', width: 1 },
		{ label: __('Percentage'), key: 'percentage', align: 'right', width: 1 },
		hasPassMark.value && !props.gradedLater
			? { label: __('Result'), key: 'result', align: 'right', width: 1.2 }
			: null,
		{ label: __('Submitted'), key: 'submitted', align: 'right', width: 1.4 },
	].filter((column) => column !== null)
)

const hasPassMark = computed(() =>
	props.attempts.some((attempt) => passMarkOf(attempt) > 0)
)

// Highest percentage; a tie goes to the latest attempt.
function bestAttempt(attempts: QuizAttempt[]) {
	return attempts.reduce<QuizAttempt | undefined>(
		(best, attempt) =>
			!best || attempt.percentage > best.percentage ? attempt : best,
		undefined
	)
}
</script>
