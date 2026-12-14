<template>
	<div>
		<div class="flex items-center justify-between mb-4">
			<h2 class="text-ink-gray-9 font-semibold">
				{{ __('Assessments') }}
			</h2>
			<Button v-if="canAddAssessments()" @click="openAssessmentForm()">
				<template #prefix>
					<span class="lucide-plus h-4 w-4" />
				</template>
				{{ __('Add') }}
			</Button>
		</div>
		<ListSkeleton
			v-if="!assessments.data && assessments.loading"
			:rows="expected || 1"
			:columns="3"
			bordered
		/>
		<div v-else-if="assessments.data?.length" class="text-sm">
			<ResponsiveListView
				docked-banner
				:columns="assessmentColumns"
				:rows="assessments.data"
				row-key="name"
				class="sm:border sm:rounded-6"
				:options="listOptions"
			>
				<template #cell="{ column, value }">
					<span v-if="column.key == 'assessment_type'">
						{{ getAssessmentTypeLabel(value) }}
					</span>
					<Badge
						v-else-if="column.key == 'status' && isNaN(value)"
						:theme="getStatusTheme(value)"
					>
						{{ value }}
					</Badge>
					<span v-else>{{ value }}</span>
				</template>
				<template #selection-actions="{ unselectAll, selections }">
					<Button
						variant="ghost"
						:label="__('Delete')"
						:loading="deleteAssessments.loading"
						@click="removeAssessments(selections, unselectAll)"
					>
						<template #icon>
							<span class="lucide-trash-2 size-4" />
						</template>
					</Button>
				</template>
			</ResponsiveListView>
		</div>
		<SectionEmptyState
			v-else
			icon="lucide-clipboard-list"
			:message="
				__(
					'Add quizzes, assignments or programming exercises for students to complete during this batch.'
				)
			"
		/>
	</div>
</template>
<script setup>
import SectionEmptyState from '@/components/SectionEmptyState.vue'
import { call, createResource, Button, Badge } from 'frappe-ui'
import { computed, inject } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { openBatchForm } from '@/composables/useBatchForms'
import ResponsiveListView from '@/components/ResponsiveListView.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'

const user = inject('$user')
const readOnlyMode = window.read_only_mode

const props = defineProps({
	batch: {
		type: String,
		required: true,
	},
	// Per-batch: a Course Creator only manages a batch they author, unlike the
	// session-wide user.data.is_instructor.
	canManage: {
		type: Boolean,
		default: false,
	},
	/** How many assessments the batch has, so the skeleton matches the list. */
	expected: {
		type: Number,
		default: 0,
	},
	rows: {
		type: Array,
	},
	columns: {
		type: Array,
	},
	options: {
		type: Object,
		default: () => ({
			selectable: true,
			totalCount: 0,
			rowCount: 0,
		}),
	},
})

const assessments = createResource({
	url: 'lms.lms.utils.get_assessments',
	params: {
		batch: props.batch,
	},
	auto: true,
	// Named so AssessmentForm can reload it through getCachedResource after
	// inserting. Keyed by batch, because BatchDetail is per-batch.
	cache: ['batchAssessments', props.batch],
})

const route = useRoute()
const router = useRouter()

const openAssessmentForm = () => {
	openBatchForm(router, 'NewAssessment', props.batch, route.hash)
}

// Batch rows: removing one needs write on the batch, as adding it does. One at
// a time, since each removal saves the same batch.
const deleteAssessments = createResource({
	async resourceFetcher({ params }) {
		for (const name of params.assessments)
			await call('frappe.client.delete', { doctype: 'LMS Assessment', name })
	},
})

const removeAssessments = (selections, unselectAll) => {
	if (deleteAssessments.loading) return
	deleteAssessments.submit(
		{ assessments: Array.from(selections) },
		{
			onSuccess(data) {
				assessments.reload()
				unselectAll()
			},
		}
	)
}

const getRowRoute = (row) => {
	if (row.assessment_type == 'LMS Assignment') {
		if (row.submission) {
			return {
				name: 'AssignmentSubmission',
				params: {
					assignmentID: row.assessment_name,
					submissionName: row.submission.name,
				},
			}
		} else {
			return {
				name: 'AssignmentSubmission',
				params: {
					assignmentID: row.assessment_name,
					submissionName: 'new',
				},
			}
		}
	} else if (row.assessment_type == 'LMS Programming Exercise') {
		if (row.submission) {
			return {
				name: 'ProgrammingExerciseSubmission',
				params: {
					exerciseID: row.assessment_name,
					submissionID: row.submission.name,
				},
			}
		} else {
			return {
				name: 'ProgrammingExerciseSubmission',
				params: {
					exerciseID: row.assessment_name,
					submissionID: 'new',
				},
			}
		}
	} else {
		return {
			name: 'QuizPage',
			params: {
				quizID: row.assessment_name,
			},
			query: { batch: props.batch },
		}
	}
}

const canAddAssessments = () => {
	if (readOnlyMode) return false
	return user.data?.is_moderator || user.data?.is_evaluator || props.canManage
}

const assessmentColumns = computed(() => {
	let columns = [
		{
			label: __('Assessment'),
			key: 'title',
		},
		{
			label: __('Type'),
			key: 'assessment_type',
			width: '10rem',
		},
	]

	if (!user.data?.is_moderator) {
		columns.push({
			label: __('Status/Percentage'),
			key: 'status',
			align: 'left',
			width: '10rem',
		})
	}
	return columns
})

const listOptions = computed(() => ({
	showTooltip: false,
	getRowRoute: (row) => getRowRoute(row),
	selectable: user.data?.is_student ? false : true,
}))

const getStatusTheme = (status) => {
	if (status === 'Pass' || status === 'Passed') {
		return 'green'
	} else if (status === 'Not Graded') {
		return 'amber'
	} else {
		return 'red'
	}
}

const getAssessmentTypeLabel = (type) => {
	if (type == 'LMS Assignment') {
		return __('Assignment')
	} else if (type == 'LMS Quiz') {
		return __('Quiz')
	} else if (type == 'LMS Programming Exercise') {
		return __('Programming Exercise')
	}
}
</script>
