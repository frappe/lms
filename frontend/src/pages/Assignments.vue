<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		:title="__('{0} Assignments').format(count.data || 0)"
		layout="list"
		:columns="assignmentColumns"
		:rows="rows"
		:list-options="listOptions"
		:total-count="count.data ?? 0"
		:loading="assignments.isValidating"
		:error="assignments.error"
		@retry="assignments.mutate()"
		:has-next-page="hasNextPage"
		v-model:page-length="limit"
		:empty-name="__('Assignments')"
		empty-icon="lucide-clipboard-list"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="page++"
	>
		<template #name>
			<SkeletonText
				v-if="count.data == null"
				text=""
				width="w-32"
				class="w-32 motion-safe:animate-pulse"
				aria-hidden="true"
				data-testid="count-skeleton"
			/>
			<template v-else>{{ __('{0} Assignments').format(count.data) }}</template>
		</template>

		<template v-if="emptyState" #empty-actions>
			<EmptyStateActions
				list="assignments"
				:create-label="__('New Assignment')"
				docs="https://docs.frappe.io/learning/assignments"
				@create="openAssignmentForm('new')"
			/>
		</template>

		<template #actions>
			<HeaderButton
				:route="{ name: 'AssignmentSubmissions' }"
				:label="__('Submissions')"
				icon="lucide-clipboard-list"
			/>
			<Button v-if="canEdit" variant="solid" @click="openAssignmentForm('new')">
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
				{{ __('New Assignment') }}
			</Button>
		</template>

		<template #filters>
			<FormControl
				type="text"
				v-model="titleFilter"
				:placeholder="__('Search')"
				:aria-label="__('Search')"
			>
				<template #prefix>
					<span class="lucide-search size-4 text-ink-gray-5" />
				</template>
			</FormControl>
			<Select
				v-model="typeFilter"
				:options="assignmentTypes"
				:placeholder="__('Type')"
				:aria-label="__('Type')"
			/>
		</template>

		<template #cell="{ column, value }">
			<div v-if="column.key == 'modified'" class="text-sm text-ink-gray-6">
				{{ value }}
			</div>
			<div v-else-if="column.key == 'type'">{{ __(value) }}</div>
			<div v-else>{{ value }}</div>
		</template>

		<template #selection-actions="{ unselectAll, selections }">
			<Button
				v-if="mayDeleteAll(selections)"
				variant="ghost"
				:label="__('Delete')"
				:loading="deleting"
				@click="deleteAssignments(selections, unselectAll)"
			>
				<template #icon>
					<span class="lucide-trash-2 size-4" aria-hidden="true" />
				</template>
			</Button>
		</template>
	</ListPage>

	<router-view @created="onAssignmentCreated" />
</template>
<script setup>
import { Button, FormControl, toast, usePageMeta } from 'frappe-ui'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'
import EmptyStateActions from '@/components/EmptyStateActions.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import Select from '@/components/Controls/Select.vue'
import { computed, inject, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
	can,
	useCan,
	useCount,
	useFrappeGetCall,
	useFrappeGetDocList,
} from '@/data'
import { sessionStore } from '../stores/session'
import { openFormRoute } from '@/composables/useFormRoute'
import { useBulkDeleteAction } from '@/utils/bulkDelete'

const dayjs = inject('$dayjs')
const { brand } = sessionStore()
const router = useRouter()
const titleFilter = ref(router.currentRoute.value.query.title || '')
const typeFilter = ref(router.currentRoute.value.query.type || '')
// What lands in this list and how to start it, for the person who would fill it;
// learners keep the default wording.
const emptyState = computed(() => {
	if (!canEdit.value) return null
	return {
		title: __('Create your first assignment'),
		description: __(
			'Ask learners to upload a file, write an answer or share a link, then grade their work.'
		),
	}
})

const readOnlyMode = window.read_only_mode
// An evaluator lists them to reach the submissions, and edits none.
const canEdit = computed(() => !readOnlyMode && can('LMS Assignment', 'create'))

// openFormRoute rather than a bare router.push: it stamps the history entry so
// the form's own Back/Escape pops it instead of replacing the list.
const openAssignmentForm = (assignmentID) => {
	// The create form is its own paramless route, so `new` cannot be carried
	// as an assignmentID the way it used to be.
	openFormRoute(
		router,
		assignmentID === 'new'
			? { name: 'NewAssignment' }
			: { name: 'AssignmentForm', params: { assignmentID } }
	)
}

// The form does not share this page's list resource — see the comment in
// AssignmentForm.vue — so a created assignment reaches the list only through
// this handler.
const onAssignmentCreated = () => reloadAssignments()

watch([titleFilter, typeFilter], () => {
	router.push({
		query: {
			title: titleFilter.value,
			type: typeFilter.value,
		},
	})
})

// Past the first page, going back to it refetches by itself.
const reloadAssignments = () => {
	if (page.value > 1) page.value = 1
	else assignments.mutate()
	count.mutate()
}

const assignmentFilter = computed(() => {
	let filters = {}
	if (titleFilter.value) {
		filters.title = ['like', `%${titleFilter.value}%`]
	}
	if (typeFilter.value && typeFilter.value.trim() !== '') {
		filters.type = typeFilter.value
	}
	return filters
})

// Lists and counts once the page has checked the user may list.
const canList = ref(false)
const mayRead = useCan('LMS Assignment', 'read')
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
watch([assignmentFilter, limit], () => (page.value = 1), { flush: 'sync' })

// Load more grows the limit, so a reload refetches every row on screen.
const assignments = reactive(
	useFrappeGetDocList(
		() => (canList.value ? 'LMS Assignment' : null),
		() => ({
			fields: ['name', 'title', 'type', 'modified', 'question', 'course'],
			filters: assignmentFilter.value,
			orderBy: { field: 'modified', order: 'desc' },
			limit: limit.value * page.value,
		})
	)
)
const rows = computed(() =>
	(assignments.data ?? []).map((row) => ({
		...row,
		modified: dayjs(row.modified).format('DD MMM YYYY'),
	}))
)
const hasNextPage = computed(
	() => (assignments.data?.length ?? 0) === limit.value * page.value
)

// Only the author of an assignment deletes it; selecting others would end in a refusal.
const deletable = reactive(
	useFrappeGetCall(
		() =>
			assignments.data?.length
				? 'lms.lms.access.assessment.get_deletable_assessments'
				: null,
		() => ({
			doctype: 'LMS Assignment',
			names: assignments.data.map((row) => row.name),
		})
	)
)
const mayDeleteAll = (selections) =>
	[...selections].every((name) => deletable.data?.message?.includes(name))

const listOptions = computed(() => ({
	showTooltip: false,
	selectable: canEdit.value && can('LMS Assignment', 'delete'),
	onRowClick: (row) => {
		if (!canEdit.value) return
		openAssignmentForm(row.name)
	},
}))

const count = reactive(
	useCount(() => (canList.value ? 'LMS Assignment' : null), assignmentFilter, {
		onError: (error) =>
			toast.error(error.message || __('Could not count the list')),
	})
)

const assignmentColumns = computed(() => {
	return [
		{
			label: __('Title'),
			key: 'title',
			width: 1,
			icon: 'lucide-file-text',
		},
		{
			label: __('Type'),
			key: 'type',
			width: 1,
			align: 'left',
			icon: 'lucide-tag',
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

const assignmentTypes = computed(() => {
	let types = [' ', 'Document', 'Image', 'PDF', 'Audio', 'URL', 'Text']
	return types.map((type) => {
		return {
			label: __(type),
			value: type,
		}
	})
})

const { deleting, run: deleteAssignments } = useBulkDeleteAction(
	'LMS Assignment',
	{
		onDeleted: reloadAssignments,
		success: (deleted) =>
			deleted === 1
				? __('Assignment deleted successfully')
				: __('{0} assignments deleted successfully').format(deleted),
		allFailed: ({ total, error }) =>
			(total === 1
				? __('Error deleting assignment: {0}')
				: __('Error deleting assignments: {0}')
			).format(error),
		partial: ({ deleted, total, error }) =>
			__(
				'{0} of {1} assignments deleted; the rest remain selected: {2}'
			).format(deleted, total, error),
	}
)

const breadcrumbs = computed(() => [
	{
		label: __('Assignments'),
		route: { name: 'Assignments' },
	},
])

usePageMeta(() => {
	return {
		title: __('Assignments'),
		icon: brand.favicon,
	}
})
</script>
