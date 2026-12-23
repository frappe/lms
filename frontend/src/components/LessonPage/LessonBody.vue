<template>
	<div v-if="showInstructorNotes" class="bg-surface-gray-2 p-3 rounded-5 mt-6">
		<h2 class="text-ink-gray-6 font-medium">
			{{ __('Instructor Notes') }}
		</h2>
		<div id="instructor-content" :class="proseClass"></div>
	</div>
	<div v-else-if="lesson.instructor_notes" :class="[proseClass, 'mt-8']">
		<LessonContent :key="lesson.name" :content="lesson.instructor_notes" />
	</div>
	<div
		v-if="contentUnreadable"
		class="flex items-center gap-3 rounded-6 bg-surface-amber-2 p-3 mt-8"
	>
		<div class="grid size-7 shrink-0 place-items-center text-ink-amber-5">
			<span class="lucide-circle-alert size-4" aria-hidden="true" />
		</div>
		<div class="flex min-w-0 flex-1 flex-col">
			<span class="text-p-sm-medium text-ink-gray-8">
				{{ __('This lesson could not be displayed') }}
			</span>
			<span class="text-p-sm text-ink-gray-6">
				{{
					__(
						'Its content is stored in a form we cannot read. Reload the page, and tell your instructor if it keeps happening.'
					)
				}}
			</span>
		</div>
	</div>
	<div
		v-else-if="lesson.content"
		:class="[
			proseClass,
			'mt-8',
			{ 'lumi-lesson': fillsPage, 'ai-lesson': isAILesson },
		]"
		@mouseup="emit('select')"
	>
		<div id="editor"></div>
	</div>
	<div v-else :class="[proseClass, 'mt-8']">
		<LessonContent
			v-if="lesson.body"
			:key="lesson.name"
			:content="lesson.body"
			:youtube="lesson.youtube"
			:quizId="lesson.quiz_id"
		/>
	</div>
	<button
		v-if="endStepNotice"
		type="button"
		class="mt-6 flex w-full items-center gap-2.5 rounded-6 bg-surface-amber-1 px-3 py-2.5 text-start text-p-sm text-ink-gray-8 hover:bg-surface-amber-2"
		data-testid="end-step-notice"
		@click="emit('openEndSteps')"
	>
		<span
			class="size-2 shrink-0 rounded-full bg-surface-amber-7"
			aria-hidden="true"
		/>
		<span class="flex-1">{{ endStepNotice }}</span>
		<span
			class="lucide-arrow-right size-4 shrink-0 text-ink-gray-6 rtl:rotate-180"
			aria-hidden="true"
		/>
	</button>
</template>
<script setup lang="ts">
import LessonContent from '@/components/LessonContent.vue'

defineProps<{
	lesson: Record<string, any>
	showInstructorNotes: boolean
	contentUnreadable: boolean
	fillsPage: boolean
	isAILesson: boolean
	/** Set on the last lesson while an end step waits. */
	endStepNotice?: string
}>()
const emit = defineEmits<{ (e: 'select' | 'openEndSteps'): void }>()

const proseClass =
	'ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal'
</script>
