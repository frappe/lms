<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		:title="__('Submissions')"
		layout="list"
		:columns="columns"
		:rows="rows"
		:loading="submissions.isValidating"
		:error="submissions.error"
		@retry="submissions.mutate()"
		:total-count="count.data ?? 0"
		:has-next-page="hasNextPage"
		v-model:page-length="limit"
		:list-options="listOptions"
		:empty-name="__('Quiz Submissions')"
		empty-icon="lucide-file-check"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="page++"
	>
		<template #actions>
			<AssessmentAuthors doctype="LMS Quiz" :name="filters.quiz || null" />
		</template>
		<template #filters>
			<Link
				doctype="LMS Quiz"
				v-model="filters.quiz"
				align="end"
				:placeholder="__('Filter by Quiz')"
				:aria-label="__('Filter by Quiz')"
			/>
			<Link
				doctype="User"
				query="lms.lms.users.search.search_users"
				v-model="filters.member"
				align="end"
				:placeholder="__('Filter by Member')"
				:aria-label="__('Filter by Member')"
			/>
			<Link
				doctype="LMS Course"
				v-model="filters.course"
				align="end"
				:placeholder="__('Filter by Course')"
				:aria-label="__('Filter by Course')"
			/>
		</template>

		<template #cell="{ column, row, value }">
			<span v-if="column.key === 'score'">
				{{ (row as { score: number }).score }} /
				{{ (row as { score_out_of: number }).score_out_of }}
			</span>
			<span v-else-if="column.key === 'percentage'">{{ value }}%</span>
			<div
				v-else-if="column.key === 'creation'"
				class="text-sm text-ink-gray-6"
			>
				{{ value }}
			</div>
			<div v-else class="truncate">{{ value }}</div>
		</template>

		<template #selection-actions="{ unselectAll, selections }">
			<Button
				variant="ghost"
				:label="__('Delete')"
				:loading="deleting"
				@click="deleteSubmissions(selections, unselectAll)"
			>
				<template #prefix>
					<span class="lucide-trash-2 size-4" aria-hidden="true" />
				</template>
			</Button>
		</template>
	</ListPage>
</template>

<script setup lang="ts">
import { Button, toast, usePageMeta } from 'frappe-ui'
import { computed, inject, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { can, useCan, useCount, useFrappeGetDocList } from '@/data'
import type { Filter } from '@/data'
import { sessionStore } from '@/stores/session'
import Link from '@/components/Controls/Link.vue'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import AssessmentAuthors from '@/components/Assessment/AssessmentAuthors.vue'
import { useBulkDeleteAction } from '@/utils/bulkDelete'
import type { LMSQuizSubmission } from '@/types/lms/LMSQuizSubmission'
import type {
	Breadcrumb,
	ListColumn,
	ListRow,
	ListViewOptions,
	QuizSubmissionFilters,
} from '@/types'

const { brand } = sessionStore()
const dayjs = inject('$dayjs') as (date: string) => {
	format: (fmt: string) => string
}
const router = useRouter()

const filterFields: Array<keyof QuizSubmissionFilters> = [
	'quiz',
	'member',
	'course',
]
const filters = ref<QuizSubmissionFilters>({ quiz: '', member: '', course: '' })

// Read here, not in onMounted. The filters watcher is a pre-flush job, so a
// mutation in the mounted hook runs after it: the list would fetch twice and
// the unfiltered response could land last.
setFiltersFromRoute()

function setFiltersFromRoute(): void {
	filterFields.forEach((field) => {
		const value = router.currentRoute.value.query[field]
		if (typeof value === 'string') filters.value[field] = value
	})
}

const activeFilters = computed(() => {
	const active: Record<string, string> = {}
	filterFields.forEach((field) => {
		if (!filters.value[field]) return
		// The member picker holds a username, never the user ID.
		active[field === 'member' ? 'member.username' : field] =
			filters.value[field]
	})
	return active
})
// Lists and counts once the page has checked the user may list.
const canList = ref(false)
const mayRead = useCan('LMS Quiz Submission', 'read')
watch(
	mayRead.data,
	(allowed) => {
		if (allowed === false) router.push({ name: 'Courses' })
		else if (allowed) canList.value = true
	},
	{ immediate: true }
)
const page = ref(1)
const limit = ref(24)

// A new filter or page size starts from the first page, in the same fetch.
watch([activeFilters, limit], () => (page.value = 1), { flush: 'sync' })

// A Pick, not the interface: ListPage's rows need an index signature.
type SubmissionRow = Pick<
	LMSQuizSubmission,
	| 'name'
	| 'quiz'
	| 'quiz_title'
	| 'member_name'
	| 'score'
	| 'score_out_of'
	| 'percentage'
	| 'course'
	| 'creation'
>

// Load more grows the limit, so a reload refetches every row on screen.
const submissions = reactive(
	useFrappeGetDocList<SubmissionRow>(
		() => (canList.value ? 'LMS Quiz Submission' : null),
		() => ({
			fields: [
				'name',
				'quiz',
				'quiz_title',
				'member_name',
				'score',
				'score_out_of',
				'percentage',
				'course',
				'creation',
			],
			// The server takes a filters dict too; the SDK types only the list form.
			filters: activeFilters.value as unknown as Filter[],
			orderBy: { field: 'creation', order: 'desc' },
			limit: limit.value * page.value,
		})
	)
)
const rows = computed(() =>
	(submissions.data ?? []).map((row) => ({
		...row,
		creation: dayjs(row.creation).format('DD MMM YYYY'),
	}))
)
const hasNextPage = computed(
	() => (submissions.data?.length ?? 0) === limit.value * page.value
)

const count = reactive(
	useCount(
		() => (canList.value ? 'LMS Quiz Submission' : null),
		activeFilters,
		{
			onError: (error) =>
				toast.error(error.message || __('Could not count the list')),
		}
	)
)

// Past the first page, going back to it refetches by itself.
function reloadSubmissions() {
	if (page.value > 1) page.value = 1
	else submissions.mutate()
	count.mutate()
}

watch(
	filters,
	() => {
		const query = { ...router.currentRoute.value.query }
		filterFields.forEach((field) => {
			if (filters.value[field]) query[field] = filters.value[field]
			else delete query[field]
		})
		router.push({ query })
	},
	{ deep: true }
)

const { deleting, run: deleteSubmissions } = useBulkDeleteAction(
	'LMS Quiz Submission',
	{
		onDeleted: reloadSubmissions,
		success: () => __('Submissions deleted successfully'),
		partial: ({ failed, total, error }) =>
			__('{0} of {1} submissions could not be deleted: {2}').format(
				failed,
				total,
				error
			),
	}
)

const listOptions = computed<ListViewOptions>(() => ({
	// Graded work is kept: only System Managers delete it.
	selectable: can('LMS Quiz Submission', 'delete'),
	showTooltip: false,
	getRowRoute: (row: ListRow) => ({
		name: 'QuizSubmission',
		params: { submission: String(row.name) },
	}),
}))

const columns = computed<ListColumn[]>(() => [
	{ label: __('Member'), key: 'member_name', width: 2, icon: 'lucide-user' },
	{
		label: __('Quiz'),
		key: 'quiz_title',
		width: 2,
		icon: 'lucide-help-circle',
	},
	{
		label: __('Score'),
		key: 'score',
		width: 1,
		align: 'center',
		icon: 'lucide-hash',
	},
	{
		label: __('Percentage'),
		key: 'percentage',
		width: 0.75,
		align: 'center',
		icon: 'lucide-percent',
	},
	{
		label: __('Submitted On'),
		key: 'creation',
		width: 1,
		align: 'right',
		icon: 'lucide-clock',
	},
])

// A filter is not a place, so the trail never names the quiz in scope. The quiz
// is already named by the filter control and by every row's Quiz column.
// Only instructors and moderators reach this page.
const emptyState = {
	title: __('No quiz attempts yet'),
	description: __(
		'Each time a learner takes a quiz, their answers and score show up here.'
	),
}

const breadcrumbs = computed<Breadcrumb[]>(() => [
	{ label: __('Quizzes'), route: { name: 'Quizzes' } },
	{ label: __('Submissions') },
])

usePageMeta(() => ({
	title: __('Quiz Submissions'),
	icon: brand.favicon,
}))
</script>
