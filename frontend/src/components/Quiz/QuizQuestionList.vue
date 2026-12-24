<template>
	<EmptyStateLayout
		v-if="!rows.length && !draft"
		name="Questions"
		icon="lucide-circle-dot"
		:title="__('No questions yet')"
		:description="
			__(
				'Add your first question and edit it right here. Choices, correct answers and explanations all in one card.'
			)
		"
	>
		<Button v-if="!locked" variant="subtle" @click="emit('addBlank')">
			<template #prefix><span class="lucide-plus size-4" /></template>
			{{ __('New question') }}
		</Button>
	</EmptyStateLayout>

	<template v-else>
		<Draggable
			:list="rows"
			item-key="name"
			handle=".drag-handle"
			class="space-y-3"
			:disabled="reorderDisabled"
		>
			<template #item="{ element, index }">
				<div v-show="matchesSearch(element)">
					<QuestionCard
						:row="element"
						:index="index"
						:quizName="quizName"
						:editing="editingNames.has(element.name)"
						:reorderDisabled="reorderDisabled"
						:usageCount="questionMeta[element.question ?? '']?.quizzes || 1"
						:meta="questionMeta[element.question ?? ''] || null"
						:readOnly="locked"
						:allowedUiTypes="allowedUiTypesFor(typeRows, element.name)"
						@edit="emit('edit', element)"
						@done="emit('done', element.name)"
						@dirty-change="emit('dirtyChange', element, $event)"
						@changed="emit('changed', element, $event)"
						@deleted="emit('deleted', element)"
						@duplicated="emit('duplicated', element, $event)"
					/>
				</div>
			</template>
		</Draggable>

		<div v-if="draft" class="mt-3" data-testid="draft-card">
			<QuestionCard
				:row="draft"
				:index="rows.length"
				:quizName="quizName"
				:draft="true"
				:allowedUiTypes="allowedUiTypesFor(typeRows, draft.name)"
				:persisting="persisting"
				@request-persist="emit('persistDraft', $event)"
				@draft-discarded="emit('discardDraft')"
				@type-changed="emit('draftTypeChanged', $event)"
			/>
		</div>
	</template>
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'
import Draggable from 'vuedraggable'
import QuestionCard from '@/components/Quiz/QuestionCard.vue'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'
import { allowedUiTypesFor } from '@/utils/quizQuestion'
import type { QuestionFields } from '@/utils/quizQuestion'
import type { QuizFormRow, QuizQuestionType } from '@/types'

/** What `get_question_meta` says about a question: where it is used and its type. */
export type QuestionMeta = {
	quizzes?: number
	type?: QuizQuestionType
	multiple?: number
}

const props = defineProps<{
	quizName: string
	/** The quiz's own question rows; dragging reorders them in place. */
	rows: QuizFormRow[]
	draft: QuizFormRow | null
	/** Rows plus an open draft: the mixing rule covers the whole quiz. */
	typeRows: QuizFormRow[]
	questionMeta: Record<string, QuestionMeta>
	editingNames: Set<string>
	searchQuery: string
	locked: boolean
	reorderDisabled: boolean
	persisting: boolean
}>()

const emit = defineEmits<{
	addBlank: []
	edit: [row: QuizFormRow]
	done: [name: string]
	dirtyChange: [row: QuizFormRow, isDirty: boolean]
	changed: [row: QuizFormRow, changes: Partial<QuizFormRow>]
	deleted: [row: QuizFormRow]
	duplicated: [row: QuizFormRow, payload: Omit<QuizFormRow, 'name'>]
	persistDraft: [payload: { question_doc: QuestionFields; marks: number }]
	discardDraft: []
	draftTypeChanged: [change: Pick<QuizFormRow, 'type' | 'multiple'>]
}>()

const matchesSearch = (row: QuizFormRow): boolean =>
	!props.searchQuery ||
	(row.question_detail || '')
		.toLowerCase()
		.includes(props.searchQuery.toLowerCase())
</script>
