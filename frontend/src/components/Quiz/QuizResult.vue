<template>
	<div class="space-y-5 p-4 sm:p-6">
		<h2 ref="heading" tabindex="-1" class="sr-only">
			{{ __('Quiz result') }}
		</h2>
		<p v-if="result.is_open_ended" class="text-p-base text-ink-gray-7">
			{{
				__(
					"Your submission has been successfully saved. The instructor will review and grade it shortly, and you'll be notified of your final result."
				)
			}}
		</p>
		<template v-else>
			<div class="flex flex-wrap items-center gap-x-7 gap-y-4">
				<div class="relative size-28 shrink-0" :class="tone">
					<svg
						viewBox="0 0 36 36"
						class="size-28 -rotate-90"
						aria-hidden="true"
					>
						<circle
							cx="18"
							cy="18"
							r="16.5"
							fill="none"
							stroke-width="1"
							class="stroke-[color:var(--outline-gray-2)]"
						/>
						<circle
							v-if="percent > 0"
							cx="18"
							cy="18"
							r="16.5"
							fill="none"
							stroke-width="1"
							stroke-linecap="round"
							stroke="currentColor"
							pathLength="100"
							:stroke-dasharray="`${percent} 100`"
						/>
					</svg>
					<span class="sr-only">{{
						__('{0} of {1} marks').format(result.score, result.score_out_of)
					}}</span>
					<div
						class="absolute inset-0 flex flex-col items-center justify-center tabular-nums"
						aria-hidden="true"
					>
						<span class="text-2xl font-semibold text-ink-gray-9">{{
							result.score
						}}</span>
						<span class="text-xs text-ink-gray-6">{{
							__('of {0} marks').format(result.score_out_of)
						}}</span>
					</div>
				</div>
				<div class="min-w-0 flex-1 space-y-3">
					<p
						data-testid="quiz-verdict"
						class="text-xl font-semibold text-ink-gray-9"
					>
						{{ verdict }}
					</p>
					<div class="max-w-sm space-y-2">
						<div
							class="relative h-1 rounded-full bg-surface-gray-2"
							role="img"
							:aria-label="
								passMark
									? __('You scored {0}%. The pass mark is {1}%.').format(
											percent,
											passMark
									  )
									: __('You scored {0}%.').format(percent)
							"
						>
							<div
								class="absolute inset-y-0 start-0 rounded-full bg-current"
								:class="tone"
								:style="{ width: `${percent}%` }"
							/>
							<div
								v-if="passMark"
								class="absolute -top-1 h-3 w-0.5 rounded-full bg-surface-gray-7"
								:style="{ insetInlineStart: `${passMark}%` }"
								aria-hidden="true"
							/>
						</div>
						<div
							class="flex flex-wrap justify-between gap-x-4 text-sm tabular-nums"
							aria-hidden="true"
						>
							<span class="font-semibold text-ink-gray-9">{{
								__('You scored {0}%').format(percent)
							}}</span>
							<span v-if="passMark" class="text-ink-gray-6">{{
								__('Pass mark {0}%').format(passMark)
							}}</span>
						</div>
					</div>
					<div
						v-if="canRetake || inVideo || retakeNote"
						class="flex flex-wrap items-center gap-3 pt-1"
					>
						<Button v-if="inVideo" @click="emit('resumeVideo')">
							{{ __('Resume Video') }}
						</Button>
						<Button
							v-if="canRetake"
							:variant="result.pass ? 'ghost' : 'solid'"
							:class="result.pass ? '-ms-2' : ''"
							@click="emit('retry')"
						>
							{{ __('Try again') }}
						</Button>
						<span v-if="retakeNote" class="text-sm text-ink-gray-6">{{
							retakeNote
						}}</span>
					</div>
				</div>
			</div>
			<div v-if="counts.length" class="border-t border-outline-gray-1 pt-2">
				<component
					:is="answers.length ? 'button' : 'div'"
					:type="answers.length ? 'button' : undefined"
					class="flex w-full items-center gap-2.5 rounded-6 py-2 text-start"
					:aria-expanded="answers.length ? isAnswersOpen : undefined"
					@click="isAnswersOpen = !isAnswersOpen"
				>
					<span
						v-if="answers.length"
						class="lucide-chevron-right size-4 shrink-0 text-ink-gray-6 transition-transform"
						:class="isAnswersOpen ? 'rotate-90' : 'rtl:rotate-180'"
						aria-hidden="true"
					/>
					<span class="text-base font-semibold text-ink-gray-9">{{
						__('Your answers')
					}}</span>
					<span
						data-testid="answer-counts"
						class="ms-auto text-sm tabular-nums text-ink-gray-6"
						>{{ counts.map((count) => count.label).join(', ') }}</span
					>
				</component>
				<ol v-if="isAnswersOpen && answers.length">
					<li
						v-for="(answer, i) in answers"
						:key="i"
						class="flex items-center gap-3.5 border-t border-outline-gray-1 py-3"
					>
						<span class="w-6 shrink-0 text-sm tabular-nums text-ink-gray-6">{{
							i + 1
						}}</span>
						<span
							class="min-w-0 flex-1 break-words text-p-base text-ink-gray-9"
							>{{ answer.question }}</span
						>
						<span
							class="flex w-20 shrink-0 items-center justify-end gap-1.5 text-sm font-medium sm:w-28"
							:class="answerTone(answer)"
						>
							<span
								v-if="answer.correct === true"
								class="lucide-check size-4"
								aria-hidden="true"
							/>
							<span
								v-else-if="answer.correct === false"
								class="lucide-x size-4"
								aria-hidden="true"
							/>
							{{ answerLabel(answer) }}
						</span>
					</li>
				</ol>
			</div>
		</template>
		<p v-if="endedNote" class="text-p-base text-ink-gray-7">
			{{ endedNote }}
		</p>
		<div
			v-if="result.is_open_ended && (retakeNote || canRetake || inVideo)"
			class="flex flex-wrap items-center justify-between gap-3"
		>
			<span class="text-sm text-ink-gray-6">{{ retakeNote }}</span>
			<div class="flex items-center gap-2">
				<Button v-if="inVideo" @click="emit('resumeVideo')">
					{{ __('Resume Video') }}
				</Button>
				<Button
					v-if="canRetake"
					:variant="result.pass ? 'subtle' : 'solid'"
					@click="emit('retry')"
				>
					{{ __('Try again') }}
				</Button>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button } from 'frappe-ui'
import { attemptsLeftLabel } from '@/utils/quizSummary'
import type { QuizAnswerResult, QuizSubmissionResult } from '@/types'

const props = defineProps<{
	result: QuizSubmissionResult
	passingPercentage?: number
	isProctored: boolean
	maxViolations?: number
	submissionReason: string
	attemptsRemain: boolean
	attemptsLeft: number | null
	inVideo: boolean
}>()

const emit = defineEmits<{ retry: []; resumeVideo: [] }>()

const heading = ref<HTMLElement | null>(null)
const isAnswersOpen = ref(false)

// The summary replaces the question in place: the parent moves focus here after a submit.
defineExpose({ focus: () => heading.value?.focus() })

const passMark = computed(() => Number(props.passingPercentage) || 0)

// Ending on the violation cap is the instructor's call to undo, not a retry.
const endedOnViolations = computed(
	() => props.isProctored && props.submissionReason === 'max_violations'
)
const canRetake = computed(
	() => props.attemptsRemain && !endedOnViolations.value
)

const endedNote = computed(() => {
	if (endedOnViolations.value)
		return __(
			'Submitted automatically after {0} of {0} violations. If you wish to try again, reach out to the instructor.'
		).format(props.maxViolations)
	if (props.submissionReason === 'timer_expired')
		return __('Submitted automatically when the time ran out.')
	return ''
})

// Ending on violations says what to do next in the line above it.
const retakeNote = computed(() => {
	if (endedOnViolations.value) return ''
	if (!props.attemptsRemain) return __('No attempts left.')
	return props.attemptsLeft === null
		? ''
		: attemptsLeftLabel(props.attemptsLeft)
})

const percent = computed(() => Math.round(props.result.percentage))
const tone = computed(() =>
	props.result.pass ? 'text-ink-green-6' : 'text-ink-amber-5'
)
const verdict = computed(() => {
	if (!props.result.pass) return __('Not passed yet')
	return percent.value >= 100 ? __('Passed. Every answer right.') : __('Passed')
})

const answers = computed(() => props.result.answers ?? [])

// Only the counts that apply: a check that was answered in full says nothing of unanswered.
const counts = computed(() => {
	const { correct, wrong = 0, unanswered = 0 } = props.result
	if (correct === undefined) return []
	return [
		{ label: __('{0} correct').format(correct), count: 1 },
		{ label: __('{0} to revisit').format(wrong), count: wrong },
		{ label: __('{0} not answered').format(unanswered), count: unanswered },
	].filter((row) => row.count)
})

const answerLabel = (answer: QuizAnswerResult): string => {
	if (answer.correct === true) return __('Correct')
	return answer.correct === false ? __('Revisit') : __('Not answered')
}
const answerTone = (answer: QuizAnswerResult): string => {
	if (answer.correct === true) return 'text-ink-green-7'
	return answer.correct === false ? 'text-ink-red-6' : 'text-ink-gray-6'
}
</script>
