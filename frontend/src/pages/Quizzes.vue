<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		layout="list"
		:columns="quizColumns"
		:rows="rows"
		:list-options="listOptions"
		:loading="quizzes.isValidating"
		:total-count="count.data ?? 0"
		:has-next-page="hasNextPage"
		v-model:page-length="limit"
		v-model:search="search"
		:empty-name="__('Quizzes')"
		empty-icon="lucide-circle-help"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="page++"
	>
		<template #name="{ totalCount }">
			<SkeletonText
				v-if="quizzes.isLoading"
				text=""
				width="w-32"
				class="w-32 motion-safe:animate-pulse"
				aria-hidden="true"
				data-testid="count-skeleton"
			/>
			<template v-else>
				{{ __('{0} Quizzes').format(totalCount || 0) }}
			</template>
		</template>

		<template v-if="emptyState" #empty-actions>
			<EmptyStateActions
				list="quizzes"
				:create-label="__('New Quiz')"
				docs="https://docs.frappe.io/learning/quizzes"
				@create="createQuiz"
			/>
		</template>

		<template #actions>
			<HeaderButton
				:route="{ name: 'QuizSubmissions' }"
				:label="__('Submissions')"
				icon="lucide-file-check"
			/>
			<HeaderButton
				v-if="canEdit"
				:route="{ name: 'Questions' }"
				:label="__('Questions')"
				icon="lucide-circle-help"
			/>
			<Button v-if="canEdit" variant="solid" @click="createQuiz">
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
				{{ __('New Quiz') }}
			</Button>
		</template>

		<template #cell="{ column, row, value }">
			<Checkbox
				v-if="column.key == 'show_answers'"
				:modelValue="Boolean(value)"
				:disabled="true"
			/>
			<div v-else-if="column.key == 'modified'" class="text-sm text-ink-gray-6">
				{{ value }}
			</div>
			<div v-else class="truncate">{{ value }}</div>
		</template>

		<template #selection-actions="{ selections }">
			<span class="sr-only" role="status">{{ deleteAnnouncement }}</span>
			<Button
				variant="ghost"
				:label="deleting ? __('Deleting…') : __('Delete')"
				:aria-disabled="deleting"
				:class="deleting ? 'cursor-not-allowed' : ''"
				@click="deleteQuiz(selections)"
			>
				<template #icon>
					<span
						class="lucide-trash-2 size-4"
						:class="deleting ? 'opacity-60' : ''"
						aria-hidden="true"
					/>
				</template>
			</Button>
		</template>
	</ListPage>
</template>
<script setup>
import { Button, Checkbox, toast, usePageMeta } from 'frappe-ui'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'
import EmptyStateActions from '@/components/EmptyStateActions.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import { useRouter } from 'vue-router'
import { computed, inject, onMounted, reactive, ref, watch } from 'vue'
import { refDebounced } from '@vueuse/core'
import { can, useCount, useFrappeGetDocList } from '@/data'

import { sessionStore } from '@/stores/session'
import { useBulkDeleteAction } from '@/utils/bulkDelete'

const { brand } = sessionStore()
const user = inject('$user')
const dayjs = inject('$dayjs')
const router = useRouter()
const search = ref('')
// What lands in this list and how to start it, for the person who would fill it;
// learners keep the default wording.
const emptyState = computed(() => {
	if (!canEdit.value) return null
	return {
		title: __('Create your first quiz'),
		description: __(
			'Check what learners understood with multiple choice, short answer or open ended questions.'
		),
	}
})

const readOnlyMode = window.read_only_mode
// An evaluator lists them to reach the submissions, and edits none.
const canEdit = computed(() => !readOnlyMode && can('LMS Quiz', 'create'))

onMounted(() => {
	if (
		!user.data?.is_moderator &&
		!user.data?.is_instructor &&
		!user.data?.is_evaluator
	) {
		router.push({ name: 'Courses' })
		return
	}
	canList.value = true
})

const filters = refDebounced(
	computed(() =>
		search.value ? { title: ['like', `%${search.value}%`] } : {}
	),
	300
)
// Lists and counts once the page has checked the user may list.
const canList = ref(false)
const page = ref(1)
const limit = ref(24)

// A new filter or page size starts from the first page, in the same fetch.
watch([filters, limit], () => (page.value = 1), { flush: 'sync' })

// Load more grows the limit, so a reload refetches every row on screen.
const quizzes = reactive(
	useFrappeGetDocList(
		() => (canList.value ? 'LMS Quiz' : null),
		() => ({
			fields: [
				'name',
				'title',
				'passing_percentage',
				'total_marks',
				'show_answers',
				'max_attempts',
				'modified',
			],
			filters: filters.value,
			orderBy: { field: 'modified', order: 'desc' },
			limit: limit.value * page.value,
		})
	)
)
const rows = computed(() =>
	(quizzes.data ?? []).map((row) => ({
		...row,
		modified: dayjs(row.modified).format('DD MMM YYYY'),
	}))
)
const hasNextPage = computed(
	() => (quizzes.data?.length ?? 0) === limit.value * page.value
)

const count = reactive(
	useCount(() => (canList.value ? 'LMS Quiz' : null), filters, {
		onError: (error) =>
			toast.error(error.message || __('Could not count the list')),
	})
)

// Past the first page, going back to it refetches by itself.
function reloadQuizzes() {
	if (page.value > 1) page.value = 1
	else quizzes.mutate()
	count.mutate()
}

const listOptions = computed(() => ({
	showTooltip: false,
	selectable: canEdit.value,
	...(canEdit.value && {
		getRowRoute: (row) => ({
			name: 'QuizForm',
			params: { quizID: row.name },
		}),
	}),
}))

// Nothing is written here. A quiz named "Untitled Quiz" before the author had
// typed anything took its docname from that placeholder and kept it for good.
const createQuiz = () => router.push({ name: 'NewQuiz' })

const {
	deleting,
	announcement: deleteAnnouncement,
	run: deleteQuiz,
} = useBulkDeleteAction('LMS Quiz', {
	announcement: () => __('Deleting quizzes…'),
	onDeleted: reloadQuizzes,
	success: (deleted) =>
		deleted === 1
			? __('Quiz deleted successfully')
			: __('{0} quizzes deleted successfully').format(deleted),
	allFailed: ({ total, error }) =>
		(total === 1
			? __('Error deleting quiz: {0}')
			: __('Error deleting quizzes: {0}')
		).format(error),
	partial: ({ deleted, total, error }) =>
		__('{0} of {1} quizzes deleted; the rest remain selected: {2}').format(
			deleted,
			total,
			error
		),
})

const quizColumns = computed(() => {
	return [
		{
			label: __('Title'),
			key: 'title',
			width: 2,
			icon: 'lucide-file-text',
		},
		{
			label: __('Total Marks'),
			key: 'total_marks',
			hideOnMobile: true,
			width: 0.5,
			align: 'left',
			icon: 'lucide-hash',
		},
		{
			label: __('Passing Percentage'),
			key: 'passing_percentage',
			hideOnMobile: true,
			width: 1,
			align: 'left',
			icon: 'lucide-percent',
		},
		{
			label: __('Max Attempts'),
			key: 'max_attempts',
			hideOnMobile: true,
			width: 0.5,
			align: 'left',
			icon: 'lucide-repeat',
		},
		{
			label: __('Show Answers'),
			key: 'show_answers',
			hideOnMobile: true,
			width: 0.5,
			align: 'left',
			icon: 'lucide-eye',
		},
		{
			label: __('Updated On'),
			key: 'modified',
			width: 1,
			align: 'left',
			icon: 'lucide-clock',
		},
	]
})

const breadcrumbs = computed(() => {
	return [
		{
			label: __('Quizzes'),
			route: {
				name: 'Quizzes',
			},
		},
	]
})

usePageMeta(() => {
	return {
		title: __('Quizzes'),
		icon: brand.favicon,
	}
})
</script>
