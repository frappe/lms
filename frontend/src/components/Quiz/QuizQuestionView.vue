<template>
	<div>
		<div
			class="flex h-12 items-center gap-3 border-b border-outline-gray-1 bg-surface-gray-1 px-4 sm:px-6"
		>
			<span class="shrink-0 text-sm text-ink-gray-6">
				{{ progressText }}
			</span>
			<div
				role="progressbar"
				class="w-40 min-w-0 [&>div>div]:bg-surface-gray-4"
				:aria-label="__('Quiz progress')"
				aria-valuemin="0"
				:aria-valuemax="total"
				:aria-valuenow="number"
				:aria-valuetext="progressText"
			>
				<Progress
					size="md"
					aria-hidden="true"
					:value="(number / total) * 100"
				/>
			</div>
			<span class="ms-auto shrink-0 text-sm text-ink-gray-6">
				{{ marks == 1 ? __('1 mark') : __('{0} marks').format(marks) }}
			</span>
		</div>

		<div class="space-y-5 p-4 sm:p-6">
			<div class="space-y-1.5">
				<div class="text-sm text-ink-gray-6">
					{{ instructions }}
				</div>
				<div
					:id="questionTextId"
					class="text-p-lg font-semibold text-ink-gray-9 break-words [&_img]:h-auto [&_img]:max-w-full"
					v-safe-html:rich="details.question"
				></div>
			</div>

			<div
				v-if="details.type == 'Choices'"
				:role="details.multiple ? 'group' : 'radiogroup'"
				:aria-labelledby="questionTextId"
				class="flex flex-col gap-1.5"
			>
				<template v-for="index in MAX_OPTIONS" :key="index">
					<OptionRow
						v-if="details[`option_${index}`]"
						:letter="optionLetter(index)"
						:state="optionState(index)"
						:tag="optionTag(index)"
					>
						<template #control>
							<input
								:type="details.multiple ? 'checkbox' : 'radio'"
								:name="`${optionGroup}-${number}`"
								class="absolute size-px opacity-0"
								:disabled="
									!!verdicts.length || (showsAnswers && answeredEarlier)
								"
								:checked="!!selectedOptions[index - 1]"
								@change="emit('mark', index)"
							/>
							<span v-if="optionVerdict(index)" class="sr-only">{{
								optionVerdict(index)
							}}</span>
						</template>
						<span v-safe-html:rich="details[`option_${index}`]"></span>
						<template
							v-if="
								verdicts.length &&
								verdicts[index - 1] !== undefined &&
								details[`explanation_${index}`]
							"
							#explanation
						>
							{{ details[`explanation_${index}`] }}
						</template>
					</OptionRow>
				</template>
				<div role="status" class="sr-only">
					<span
						v-if="verdicts.length && showsAnswers"
						data-testid="quiz-feedback"
						>{{ isChoiceCorrect ? __('Correct') : __('Incorrect') }}</span
					>
				</div>
			</div>
			<div v-else-if="details.type == 'User Input'" class="space-y-3">
				<FormControl
					v-model="answer"
					type="textarea"
					:aria-labelledby="questionTextId"
					:disabled="!!verdicts.length"
				/>
				<div role="status" class="empty:absolute">
					<FeedbackBanner
						v-if="verdicts.length"
						data-testid="quiz-feedback"
						:correct="!!verdicts[0]"
					>
						{{ verdicts[0] ? __('Correct') : __('Incorrect') }}
					</FeedbackBanner>
				</div>
			</div>
			<div v-else>
				<RichTextEditor
					:content="answer"
					@change="(value) => (answer = value)"
					:editable="true"
					:fixedMenu="true"
					minHeight="7rem"
					:ariaLabelledby="questionTextId"
				/>
			</div>

			<div class="flex flex-wrap items-center gap-4 pt-2">
				<div class="flex-1">
					<Checkbox
						v-if="!showsAnswers"
						:label="__('Mark for review')"
						:model-value="isMarkedForReview"
						@update:model-value="(checked) => emit('review', !!checked)"
					/>
					<span
						v-else-if="details.type == 'Open Ended'"
						class="text-sm text-ink-gray-6"
					>
						{{ __('Marked by your instructor') }}
					</span>
				</div>
				<div class="flex flex-1 justify-end gap-2">
					<Button v-if="!showsAnswers && number > 1" @click="emit('previous')">
						<span>{{ __('Previous') }}</span>
					</Button>
					<Button
						v-if="
							showsAnswers &&
							!verdicts.length &&
							!answeredEarlier &&
							details.type != 'Open Ended'
						"
						variant="solid"
						:loading="isChecking"
						@click="emit('check')"
					>
						<span>{{ __('Check') }}</span>
					</Button>
					<Button
						v-else-if="number != total"
						:variant="showsAnswers ? 'solid' : 'subtle'"
						@click="emit('next')"
					>
						<span>{{ __('Next') }}</span>
					</Button>
					<Button
						v-else-if="!preview"
						variant="solid"
						:loading="isSubmitting"
						:disabled="isSubmitting"
						@click="emit('submit')"
					>
						<span>{{ __('Submit') }}</span>
					</Button>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, useId } from 'vue'
import { Button, Checkbox, FormControl, Progress } from 'frappe-ui'
import { MAX_OPTIONS } from '@/utils/quizQuestion'
import RichTextEditor from '@/components/RichTextEditor.vue'
import FeedbackBanner from '@/components/Assessment/FeedbackBanner.vue'
import OptionRow from '@/components/Assessment/OptionRow.vue'
import type { AnswerVerdict, QuizQuestionDetails } from '@/types'

const props = defineProps<{
	details: QuizQuestionDetails
	marks?: number
	/** 1-based place of this question in the attempt. */
	number: number
	total: number
	/** The quiz checks each answer as it is given. */
	showsAnswers: boolean
	verdicts: AnswerVerdict[]
	selectedOptions: number[]
	answeredEarlier: boolean
	isMarkedForReview: boolean
	isChecking: boolean
	isSubmitting: boolean
	preview: boolean
}>()

const answer = defineModel<string | null>({ required: true })

const emit = defineEmits<{
	mark: [index: number]
	review: [checked: boolean]
	previous: []
	check: []
	next: []
	submit: []
}>()

// Native radios group by name across the page, and a lesson can show two quizzes.
const optionGroup = useId()
const questionTextId = useId()

const progressText = computed(() =>
	__('Question {0} of {1}').format(props.number, props.total)
)

const instructions = computed(() => {
	if (props.details.type == 'Open Ended') return __('Written response')
	if (props.details.type != 'Choices') return __('Type your answer')
	return props.details.multiple
		? __('Choose all answers that apply')
		: __('Choose one answer')
})

const isChoiceCorrect = computed(
	() => !props.verdicts.some((verdict) => verdict == 0 || verdict == 2)
)

// Each answer is keyed by its place among the answers shown, A for the first.
const optionLetter = (index: number): string => {
	let place = 0
	for (let i = 1; i <= index; i++) if (props.details[`option_${i}`]) place++
	return String.fromCharCode(64 + place)
}

const optionState = (index: number) => {
	if (!props.verdicts.length)
		return props.selectedOptions[index - 1] ? 'selected' : 'idle'
	const verdict = props.verdicts[index - 1]
	if (verdict == 1 || verdict == 2) return 'right'
	return verdict == 0 ? 'wrong' : 'faded'
}

// Spoken in place of the tag, which says right or wrong only by its colour.
const optionVerdict = (index: number): string => {
	const verdict = props.verdicts[index - 1]
	if (verdict == 1) return __('Your answer, correct')
	if (verdict == 2) return __('Correct answer')
	return verdict == 0 ? __('Your answer, incorrect') : ''
}

const optionTag = (index: number): string => {
	const verdict = props.verdicts[index - 1]
	if (verdict == 2) return __('Right answer')
	return verdict == 0 || verdict == 1 ? __('Your answer') : ''
}
</script>
