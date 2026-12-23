<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		:title="__('{0} Exercises').format(totalExercises.data?.message || 0)"
		layout="list"
		:columns="columns"
		:rows="exercises.data ?? []"
		:list-options="listOptions"
		:total-count="totalExercises.data?.message ?? 0"
		:loading="exercises.isValidating"
		:error="exercises.error"
		@retry="exercises.mutate()"
		:has-next-page="hasNextPage"
		v-model:page-length="pageLength"
		:empty-name="__('Programming Exercises')"
		empty-icon="lucide-code"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="page++"
	>
		<template #name>
			<SkeletonText
				v-if="totalExercises.data?.message == null"
				text=""
				width="w-32"
				class="w-32 motion-safe:animate-pulse"
				aria-hidden="true"
				data-testid="count-skeleton"
			/>
			<template v-else>{{
				__('{0} Exercises').format(totalExercises.data?.message)
			}}</template>
		</template>

		<template v-if="emptyState" #empty-actions>
			<EmptyStateActions
				list="programming_exercises"
				:create-label="__('New Programming Exercise')"
				docs="https://docs.frappe.io/learning/assessments/programming-exercise"
				@create="openExerciseForm('new')"
			/>
		</template>

		<template #actions>
			<HeaderButton
				:route="{ name: 'ProgrammingExerciseSubmissions' }"
				:label="__('Submissions')"
				icon="lucide-clipboard-list"
			/>
			<Button v-if="canEdit" variant="solid" @click="openExerciseForm('new')">
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
				{{ __('New Programming Exercise') }}
			</Button>
		</template>

		<template #filters>
			<FormControl
				v-model="titleFilter"
				:placeholder="__('Search')"
				:aria-label="__('Search')"
			>
				<template #prefix>
					<span class="lucide-search size-4 text-ink-gray-5" />
				</template>
			</FormControl>
			<Select
				v-model="languageFilter"
				:options="languages"
				:placeholder="__('Type')"
				:aria-label="__('Type')"
			/>
		</template>

		<template #cell="{ column, value }">
			<div v-if="column.key == 'modified'" class="text-sm text-ink-gray-6">
				{{ dayjs(value as string).format('MMM D, YYYY') }}
			</div>
			<div v-else>{{ value }}</div>
		</template>

		<template #selection-actions="{ unselectAll, selections }">
			<Button
				v-if="mayDeleteAll(selections)"
				variant="ghost"
				:label="__('Delete')"
				@click="showDeleteConfirmation(selections, unselectAll)"
			>
				<template #icon>
					<span class="lucide-trash-2 size-4" aria-hidden="true" />
				</template>
			</Button>
		</template>
	</ListPage>
</template>
<script setup lang="ts">
import { computed, inject, reactive, ref, watch } from 'vue'
import type dayjsType from 'dayjs'
import { Button, dialog, FormControl, usePageMeta } from 'frappe-ui'
import {
	can,
	useCan,
	useFrappeGetCall,
	useFrappeGetDocList,
	type Filter,
} from '@/data'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'
import EmptyStateActions from '@/components/EmptyStateActions.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import Select from '@/components/Controls/Select.vue'
import type { ListRow } from '@/types'
import { useBulkDeleteAction } from '@/utils/bulkDelete'

import { sessionStore } from '@/stores/session'
import { useRouter } from 'vue-router'

// What lands in this list and how to start it, for the person who would fill it;
// learners keep the default wording.
const emptyState = computed(() => {
	if (!canEdit.value) return null
	return {
		title: __('Create your first programming exercise'),
		description: __(
			'Learners write and run code in the browser, and test cases check their answers.'
		),
	}
})

const readOnlyMode = window.read_only_mode
// An evaluator lists them to reach the submissions, and edits none.
const canEdit = computed(
	() => !readOnlyMode && can('LMS Programming Exercise', 'create')
)
const { brand } = sessionStore()
const dayjs = inject<typeof dayjsType>('$dayjs')!
const titleFilter = ref<string>('')
const languageFilter = ref<string | null>('')
const router = useRouter()

// Lists and counts once the page has checked the user may list.
const canList = ref(false)

const mayRead = useCan('LMS Programming Exercise', 'read')
watch(
	mayRead.data,
	(allowed) => {
		if (allowed === false)
			router.push({ name: 'ProgrammingExerciseSubmissions' })
		else if (allowed) canList.value = true
	},
	{ immediate: true }
)

const page = ref(1)
const pageLength = ref(24)

const filters = computed(() => {
	const active: Record<string, unknown> = {}
	if (titleFilter.value) {
		active['title'] = ['like', `%${titleFilter.value}%`]
	}
	if (languageFilter.value && languageFilter.value.trim() !== '') {
		active['language'] = languageFilter.value
	}
	return active
})

// A new filter or page size starts from the first page, in the same fetch.
watch([filters, pageLength], () => (page.value = 1), { flush: 'sync' })

// Load more grows the limit. Kept across page loads, as the old cached list was.
const exercises = reactive(
	useFrappeGetDocList<ListRow>(
		() => (canList.value ? 'LMS Programming Exercise' : null),
		() => ({
			fields: ['name', 'title', 'language', 'problem_statement', 'modified'],
			// The server takes a filters dict too; the SDK types only the list form.
			filters: filters.value as unknown as Filter[],
			orderBy: { field: 'modified', order: 'desc' },
			limit: pageLength.value * page.value,
		}),
		undefined,
		{ persist: true }
	)
)
const hasNextPage = computed(
	() => (exercises.data?.length ?? 0) === pageLength.value * page.value
)

// A plain push, not openFormRoute: the marker it stamps exists so a dialog's
// own close can pop the entry it opened, and the form is a page now — it goes
// back through its breadcrumbs.
const openExerciseForm = (exerciseID: string) => {
	router.push(
		exerciseID === 'new'
			? { name: 'NewProgrammingExercise' }
			: { name: 'ProgrammingExerciseForm', params: { exerciseID } }
	)
}

// Only the author of an exercise deletes it; selecting others would end in a refusal.
const deletable = reactive(
	useFrappeGetCall<{ message: string[] }>(
		() =>
			exercises.data?.length
				? 'lms.lms.access.assessment.get_deletable_assessments'
				: null,
		() => ({
			doctype: 'LMS Programming Exercise',
			names: (exercises.data ?? []).map((row) => row.name),
		})
	)
)
const mayDeleteAll = (selections: Set<string>) =>
	[...selections].every((name) => deletable.data?.message?.includes(name))

const listOptions = computed(() => ({
	showTooltip: false,
	selectable: canEdit.value && can('LMS Programming Exercise', 'delete'),
	onRowClick: (row: ListRow) => {
		if (!canEdit.value) return
		openExerciseForm(row.name as string)
	},
}))

const updateList = () => {
	exercises.mutate()
	totalExercises.mutate()
}

const { run: deleteExercises } = useBulkDeleteAction(
	'LMS Programming Exercise',
	{
		onDeleted: updateList,
		success: (deleted) =>
			deleted === 1
				? __('Exercise deleted successfully')
				: __('{0} exercises deleted successfully').format(deleted),
		partial: ({ deleted, total, error }) =>
			__('{0} of {1} exercises deleted; the rest remain selected: {2}').format(
				deleted,
				total,
				error
			),
	}
)

const showDeleteConfirmation = (
	selections: Set<string>,
	unselectAll: () => void
) => {
	dialog.confirm({
		title: __('Confirm Your Action'),
		message: __(
			'Deleting these exercises will permanently remove them from the system, along with all associated submissions. This action is irreversible. Are you sure you want to proceed?'
		),
		actions: [
			{
				label: __('Delete'),
				theme: 'red',
				variant: 'solid',
				onClick({ close }: { close: () => void }) {
					return deleteExercises(selections, unselectAll).then(close)
				},
			},
		],
	})
}

const totalExercises = reactive(
	useFrappeGetCall<{ message: number }>(
		() => (canList.value ? 'frappe.client.get_count' : null),
		() => ({ doctype: 'LMS Programming Exercise', filters: filters.value }),
		undefined,
		{
			persist: true,
		},
		'POST'
	)
)

const languages = [
	{ label: ' ', value: ' ' },
	{ label: 'Python', value: 'Python' },
	{ label: 'JavaScript', value: 'JavaScript' },
]

const columns = computed(() => {
	return [
		{
			label: __('Title'),
			key: 'title',
			width: 1,
			icon: 'lucide-file-text',
		},
		{
			label: __('Language'),
			key: 'language',
			width: 1,
			align: 'left',
			icon: 'lucide-code',
		},
		{
			label: __('Updated On'),
			key: 'modified',
			width: 1,
			icon: 'lucide-clock',
			align: 'left',
		},
	]
})

usePageMeta(() => {
	return {
		title: __('Programming Exercises'),
		icon: brand.favicon,
	}
})

const breadcrumbs = computed(() => {
	return [
		{
			label: __('Programming Exercises'),
			route: { name: 'ProgrammingExercises' },
		},
	]
})
</script>
