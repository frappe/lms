<template>
	<SubmissionsPage
		:config="isStudent ? studentConfig : config"
		:locked-filters="lockedFilters"
		:can-delete="!isStudent"
	>
		<template #cell="{ column, row, value }">
			<div v-if="column.key === 'member_name'" class="flex items-center gap-2">
				<Avatar
					:image="(row as ListRow).member_image as string"
					:label="value as string"
					size="sm"
				/>
				<span class="truncate">{{ value }}</span>
			</div>
			<Badge
				v-else-if="column.key === 'status'"
				:theme="value === 'Passed' ? 'green' : 'red'"
			>
				{{ __(value) }}
			</Badge>
			<div
				v-else-if="column.key === 'modified'"
				class="text-sm text-ink-gray-6"
			>
				{{ value }}
			</div>
			<div v-else>{{ value }}</div>
		</template>
	</SubmissionsPage>
</template>

<script setup lang="ts">
import { Avatar, Badge } from 'frappe-ui'
import { computed, inject } from 'vue'
import SubmissionsPage from '@/components/Submissions/SubmissionsPage.vue'
import type { ListRow, SessionUser, SubmissionsConfig } from '@/types'
import { serverTime } from '@/utils/dayjs'

const user = inject<SessionUser>('$user')!

const isStudent = computed<boolean>(() => !user.data?.can_review_assessments)

const lockedFilters = computed<Record<string, string>>(() => {
	const locked: Record<string, string> = {}
	if (isStudent.value && user.data?.username)
		locked['member.username'] = user.data.username
	return locked
})

const config: SubmissionsConfig = {
	doctype: 'LMS Programming Exercise Submission',
	fields: [
		'name',
		'exercise',
		'exercise_title',
		'member_name',
		'member_image',
		'status',
		'modified',
	],
	orderBy: 'modified desc',
	columns: [
		{ label: __('Member'), key: 'member_name', width: 2, icon: 'lucide-user' },
		{
			label: __('Exercise'),
			key: 'exercise_title',
			width: 2,
			icon: 'lucide-code',
		},
		{
			label: __('Status'),
			key: 'status',
			width: 1,
			align: 'left',
			icon: 'lucide-check-circle',
		},
		{
			label: __('Modified'),
			key: 'modified',
			width: 1,
			align: 'left',
			icon: 'lucide-clock',
		},
	],
	filters: [
		{
			key: 'exercise',
			doctype: 'LMS Programming Exercise',
			placeholder: __('Filter by Exercise'),
		},
		{
			key: 'member.username',
			doctype: 'User',
			query: 'lms.lms.users.search.search_users',
			placeholder: __('Filter by Member'),
		},
		{
			key: 'status',
			placeholder: __('Filter by Status'),
			options: [
				{ label: '', value: '' },
				{ label: __('Passed'), value: 'Passed' },
				{ label: __('Failed'), value: 'Failed' },
			],
		},
	],
	getRowRoute: (row: ListRow) => ({
		name: 'ProgrammingExerciseSubmission',
		params: {
			exerciseID: String(row.exercise),
			submissionID: String(row.name),
		},
	}),
	parentCrumb: {
		label: __('Programming Exercises'),
		route: { name: 'ProgrammingExercises' },
	},
	scopeCrumb: {
		filterKey: 'exercise',
		doctype: 'LMS Programming Exercise',
		titleField: 'title',
		route: (value: string) => ({
			name: 'ProgrammingExerciseForm',
			params: { exerciseID: value },
		}),
	},
	title: __('Submissions'),
	pageTitle: __('Programming Exercise Submissions'),
	emptyName: __('Programming Exercise Submissions'),
	emptyIcon: 'lucide-file-code',
	emptyTitle: __('No submissions yet'),
	emptyDescription: __(
		'Code that learners submit for your programming exercises shows up here, with test results.'
	),
	transform: (rows: ListRow[]) =>
		rows.map((row) => ({
			...row,
			modified: serverTime(row.modified as string).fromNow(),
		})),
}

// Learners hold no read on submissions; their own come from LMS methods.
const SUBMISSION_API =
	'lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission'
const studentConfig: SubmissionsConfig = {
	...config,
	filters: config.filters.filter(({ key }) => key !== 'member.username'),
	listUrl: `${SUBMISSION_API}.get_own_submissions`,
	countUrl: `${SUBMISSION_API}.get_own_submission_count`,
}
</script>
