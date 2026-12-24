<template>
	<fieldset
		:disabled="locked"
		data-testid="quiz-details-fields"
		class="m-0 min-w-0 space-y-8 border-0 p-5"
	>
		<div class="space-y-5">
			<h2 class="text-lg font-semibold text-ink-gray-9">
				{{ __('Details') }}
			</h2>
			<FormControl
				v-model="doc.title"
				:label="__('Title')"
				variant="outline"
				:required="true"
				autofocus
				@blur="emit('named')"
				@keydown.enter.prevent="emit('named')"
			/>
			<FormControl
				type="number"
				v-model="doc.max_attempts"
				:label="__('Maximum Attempts')"
				variant="outline"
			/>
			<FormControl
				type="number"
				v-model="doc.duration"
				:label="__('Duration (in minutes)')"
				variant="outline"
			/>
			<FormControl
				v-model="doc.passing_percentage"
				:label="__('Passing Percentage')"
				variant="outline"
				:required="true"
			/>
			<FormControl
				:model-value="questionCount"
				:label="__('Total Questions')"
				variant="outline"
				disabled
			/>
			<FormControl
				v-model="doc.total_marks"
				:label="__('Total Marks')"
				variant="outline"
				disabled
			/>
		</div>
		<div class="space-y-5">
			<h2 class="text-lg font-semibold text-ink-gray-9">
				{{ __('Settings') }}
			</h2>
			<BooleanSwitch
				v-model="doc.show_answers"
				size="sm"
				:label="__('Show Answers')"
				:description="
					__('Display correct answers after each question is attempted.')
				"
			/>
			<BooleanSwitch
				v-model="doc.show_submission_history"
				size="sm"
				:label="__('Show Submission History')"
				:description="__('Allow users to view their past quiz attempts.')"
			/>
			<BooleanSwitch
				v-model="doc.shuffle_questions"
				size="sm"
				:label="__('Shuffle Questions')"
				:description="__('Randomize the order of questions for each attempt.')"
			/>
			<FormControl
				v-if="doc.shuffle_questions"
				v-model="doc.limit_questions_to"
				:label="__('Limit Questions To')"
				variant="outline"
			/>
			<BooleanSwitch
				v-model="doc.enable_negative_marking"
				size="sm"
				:label="__('Enable Negative Marking')"
				:description="__('Deduct marks for incorrect answers.')"
			/>
			<FormControl
				v-if="doc.enable_negative_marking"
				v-model="doc.marks_to_cut"
				:label="__('Marks to Deduct')"
				variant="outline"
			/>
			<BooleanSwitch
				v-model="doc.enforce_fullscreen"
				size="sm"
				:label="__('Enforce Full Screen')"
				:description="
					__(
						'Require full screen on the quiz page, not inside lessons or videos.'
					)
				"
			/>
			<BooleanSwitch
				v-model="doc.enable_proctoring"
				size="sm"
				:label="__('Enable Proctoring')"
				:description="
					__(
						'Require camera access and monitor for violations during the quiz.'
					)
				"
			/>
			<FormControl
				v-if="doc.enable_proctoring"
				type="number"
				v-model="doc.max_violations"
				:label="__('Max Violations')"
				:description="
					__('Quiz auto-submits when this many violations are recorded.')
				"
				variant="outline"
				:required="true"
			/>
			<BooleanSwitch
				v-model="doc.enable_scheduling"
				size="sm"
				:label="__('Enable Scheduling')"
				:description="
					__('Restrict when learners can start and submit this quiz.')
				"
			/>
			<FormControl
				v-if="doc.enable_scheduling"
				type="datetime-local"
				:model-value="toDatetimeLocal(doc.schedule_start)"
				@update:model-value="
					(val: string) => (doc.schedule_start = fromDatetimeLocal(val))
				"
				:label="__('Schedule Start')"
				variant="outline"
				:required="true"
			/>
			<FormControl
				v-if="doc.enable_scheduling"
				type="datetime-local"
				:model-value="toDatetimeLocal(doc.schedule_end)"
				@update:model-value="
					(val: string) => (doc.schedule_end = fromDatetimeLocal(val))
				"
				:label="__('Schedule End')"
				:description="
					__('Optional. Leave empty to keep the quiz open after it starts.')
				"
				variant="outline"
			/>
		</div>
	</fieldset>
</template>

<script setup lang="ts">
import { FormControl } from 'frappe-ui'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import { toDatetimeLocal, fromDatetimeLocal } from '@/utils/schedule'
import type { QuizFormDoc } from '@/types'

defineProps<{ doc: QuizFormDoc; questionCount: number; locked: boolean }>()

const emit = defineEmits<{ named: [] }>()
</script>
