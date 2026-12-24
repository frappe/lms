<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		layout="list"
		:columns="columns"
		v-model:page-length="pageLength"
		:rows="rows"
		:list-options="listOptions"
		:list-resource="imports"
		:loading="imports.loading"
		:error="importsCall.error.value"
		@retry="importsCall.mutate()"
		:has-next-page="hasNextPage"
		:empty-name="__('Imports')"
		empty-icon="lucide-arrow-down-to-line"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="pages++"
	>
		<template #name="{ totalCount }">
			{{
				totalCount === 1
					? __('1 Import')
					: __('{0} Imports').format(totalCount || 0)
			}}
		</template>

		<template #empty-actions>
			<EmptyStateActions
				list="imports"
				:create-label="__('New Import')"
				@create="newImport"
			/>
		</template>

		<template #actions>
			<Button variant="solid" @click="newImport">
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
				{{ __('New Import') }}
			</Button>
		</template>

		<template #filters>
			<Select
				v-model="doctype"
				:options="doctypeOptions"
				:placeholder="__('Importing')"
				:aria-label="__('Importing')"
			/>
			<Select
				v-model="status"
				:options="statusOptions"
				:placeholder="__('Status')"
				:aria-label="__('Status')"
			/>
		</template>

		<template #cell="{ column, value }">
			<Badge
				v-if="column.key === 'status'"
				:theme="statusTheme[value] ?? 'gray'"
				:label="__(value)"
			/>
			<div
				v-else-if="column.key === 'creation'"
				class="text-sm text-ink-gray-6"
			>
				{{ value }}
			</div>
			<div v-else>{{ value }}</div>
		</template>
	</ListPage>
</template>
<script setup lang="ts">
import { Badge, Button, Select, usePageMeta } from 'frappe-ui'
import { useFrappeGetDocList } from '@/data'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import EmptyStateActions from '@/components/EmptyStateActions.vue'
import { sessionStore } from '@/stores/session'
import {
	canImportData,
	importTitle,
	LMS_IMPORT_DOCTYPES,
} from '@/utils/dataImport'
import { computed, inject, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const { brand } = sessionStore()
const user = inject<any>('$user')
const dayjs = inject<any>('$dayjs')
const route = useRoute()
const router = useRouter()

onMounted(() => {
	if (!canImportData(user)) router.push({ name: 'Courses' })
})

const fromQuery = (key: string) =>
	typeof route.query[key] === 'string' ? (route.query[key] as string) : ''

// Read from the URL, so the wizard's "pending imports" link lands on a
// filtered list.
const doctype = ref(fromQuery('doctype'))
const status = ref(fromQuery('status'))

const filters = computed(() => ({
	...(doctype.value && { reference_doctype: doctype.value }),
	...(status.value && { status: status.value }),
}))

const pageLength = ref(24)
// Load More widens the limit by a page. Reset before the list sees new params,
// so a filter change fetches one first page, not the old range.
const pages = ref(1)
watch([filters, pageLength], () => (pages.value = 1))

const importsCall = useFrappeGetDocList<Record<string, any>>(
	'Data Import',
	() => ({
		fields: [
			'name',
			'reference_doctype',
			'import_type',
			'status',
			'payload_count',
			'creation',
		],
		filters: filters.value as any,
		orderBy: { field: 'creation', order: 'desc' },
		limit: pageLength.value * pages.value,
	})
)

const rows = computed(() =>
	(importsCall.data.value ?? []).map((row) => ({
		...row,
		reference_doctype: importTitle(row.reference_doctype),
		import_type: __(row.import_type),
		creation: dayjs(row.creation).format('DD MMM YYYY, hh:mm a'),
	}))
)

const hasNextPage = computed(
	() => (importsCall.data.value?.length ?? 0) >= pageLength.value * pages.value
)

const imports = reactive({
	doctype: 'Data Import',
	filters,
	loading: importsCall.isValidating,
	start: computed(() => pageLength.value * (pages.value - 1)),
})

// Follows the URL too, so opening Import from the menu clears the filters.
watch(
	() => route.query,
	() => {
		doctype.value = fromQuery('doctype')
		status.value = fromQuery('status')
	}
)

watch(filters, () => {
	router.replace({
		query: {
			...(doctype.value && { doctype: doctype.value }),
			...(status.value && { status: status.value }),
		},
	})
})

const doctypeOptions = computed(() => [
	{ label: __('Everything'), value: '' },
	...LMS_IMPORT_DOCTYPES.map((value) => ({ label: importTitle(value), value })),
])

const statusTheme: Record<
	string,
	'gray' | 'blue' | 'green' | 'orange' | 'red'
> = {
	Pending: 'gray',
	'In Progress': 'blue',
	Success: 'green',
	'Partial Success': 'orange',
	Error: 'red',
	'Timed Out': 'red',
}

const statusOptions = computed(() => [
	{ label: __('Any status'), value: '' },
	...Object.keys(statusTheme).map((value) => ({ label: __(value), value })),
])

const listOptions = {
	showTooltip: false,
	selectable: false,
	getRowRoute: (row: { name: string }) => ({
		name: 'DataImport',
		params: { importName: row.name },
	}),
}

const emptyState = {
	title: __('No imports yet'),
	description: __(
		'Bring in courses, batches or categories from a spreadsheet instead of adding them one by one.'
	),
}

const newImport = () =>
	router.push({
		name: 'NewDataImport',
		params: doctype.value ? { doctype: doctype.value } : {},
	})

const columns = [
	{
		label: __('Importing'),
		key: 'reference_doctype',
		width: 1.5,
		icon: 'lucide-database',
	},
	{
		label: __('Type'),
		key: 'import_type',
		width: 1.5,
		hideOnMobile: true,
		icon: 'lucide-file-input',
	},
	{
		label: __('Status'),
		key: 'status',
		width: 1,
		icon: 'lucide-circle-dot',
	},
	{
		label: __('Records'),
		key: 'payload_count',
		width: 0.5,
		hideOnMobile: true,
		align: 'left',
		icon: 'lucide-hash',
	},
	{
		label: __('Created'),
		key: 'creation',
		width: 1.2,
		hideOnMobile: true,
		icon: 'lucide-clock',
	},
]

const breadcrumbs = [
	{ label: __('Data Import'), route: { name: 'DataImportList' } },
]

usePageMeta(() => ({
	title: __('Data Import'),
	icon: brand.favicon,
}))
</script>
