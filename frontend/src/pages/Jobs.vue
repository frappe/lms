<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		:rows="rows"
		:total-count="totalCount"
		:loading="loading"
		:has-next-page="hasNextPage"
		v-model:page-length="pageLength"
		:empty-name="__('Job Openings')"
		empty-icon="lucide-briefcase"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		:search-query="searchQuery"
		:filtered="Boolean(country || jobType?.trim() || workMode?.trim())"
		@load-more="loadMore"
		@clear-filters="clearFilters"
	>
		<template #name>
			<SkeletonText
				v-if="totalCount == null"
				text=""
				width="w-28"
				class="w-28 motion-safe:animate-pulse"
				aria-hidden="true"
				data-testid="count-skeleton"
			/>
			<template v-else>
				{{
					activeTab === 'Open'
						? __('{0} Open Jobs').format(totalCount)
						: __('{0} Closed Jobs').format(totalCount)
				}}
			</template>
		</template>

		<template v-if="emptyState" #empty-actions>
			<EmptyStateActions
				list="jobs"
				:tab="activeTab"
				:create-label="__('New Job')"
				:route="{ name: 'JobForm', params: { jobName: 'new' } }"
				docs="https://docs.frappe.io/learning/job-listing/create-a-job-listing"
			/>
		</template>

		<template #actions>
			<Button
				v-if="
					user.data?.name && settings.data?.allow_job_posting && !readOnlyMode
				"
				variant="solid"
				:route="{
					name: 'JobForm',
					params: {
						jobName: 'new',
					},
				}"
			>
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
				{{ __('New Job') }}
			</Button>
		</template>

		<template #filters>
			<TabButtons
				v-if="tabs.length > 1"
				v-model="activeTab"
				:options="tabs"
				class="!w-fit shrink-0"
			/>
			<FormControl
				type="text"
				:placeholder="__('Search')"
				:aria-label="__('Search jobs')"
				v-model="searchQuery"
			>
				<template #prefix>
					<span class="lucide-search size-4 text-ink-gray-5" />
				</template>
			</FormControl>
			<Link
				v-if="user.data"
				doctype="Country"
				v-model="country"
				:placeholder="__('Country')"
				:aria-label="__('Country')"
			/>
			<Select
				v-model="jobType"
				:options="jobTypes"
				:placeholder="__('Type')"
				:aria-label="__('Type')"
				@update:modelValue="updateJobs"
			/>
			<Select
				v-model="workMode"
				:options="workModes"
				:placeholder="__('Work Mode')"
				:aria-label="__('Work Mode')"
				@update:modelValue="updateJobs"
			/>
		</template>

		<template #card-skeleton>
			<CardSkeleton footer />
		</template>

		<template #card="{ row }">
			<router-link
				:to="{
					name: 'JobDetail',
					params: { job: row.name },
				}"
			>
				<JobCard :job="row" />
			</router-link>
		</template>
	</ListPage>
</template>
<script setup>
import { Button, FormControl, TabButtons, usePageMeta } from 'frappe-ui'
import { useFrappe, useFrappeGetCall } from '@/data'
import { sessionStore } from '@/stores/session'
import { useSettings } from '@/stores/settings'
import { inject, computed, ref, onMounted, watch } from 'vue'
import JobCard from '@/components/JobCard.vue'
import CardSkeleton from '@/components/Skeletons/CardSkeleton.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'
import Link from '@/components/Controls/Link.vue'
import Select from '@/components/Controls/Select.vue'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import EmptyStateActions from '@/components/EmptyStateActions.vue'

const user = inject('$user')
const savedFilters = history.state?.jobFilters
const jobType = ref(savedFilters?.type ?? null)
const workMode = ref(savedFilters?.work_mode ?? null)
const { brand } = sessionStore()
const { settings } = useSettings()
const searchQuery = ref(savedFilters?.search ?? '')
const country = ref(savedFilters?.country ?? null)
const filters = ref({})
const orFilters = ref({})
const closedJobs = ref(0)
const activeTab = ref(savedFilters?.status ?? 'Open')
const readOnlyMode = window.read_only_mode

onMounted(() => {
	getClosedJobCount()
	if (!savedFilters) setFiltersFromURL()
	updateJobs()
})

const getClosedJobCount = () => {
	if (!user.data?.name) return

	// Answers a non-Moderator for their own closed posts only.
	call
		.post(JOB_COUNT, { filters: { status: 'Closed' } })
		.then(({ message }) => {
			closedJobs.value = message
		})
}

const JOB_COUNT =
	'lms.job.doctype.job_opportunity.job_opportunity.get_job_opportunities_count'
const JOBS =
	'lms.job.doctype.job_opportunity.job_opportunity.get_job_opportunities'
const { call } = useFrappe()

// The filters last applied; nothing is fetched before the first updateJobs().
const query = ref(null)
const pageLength = ref(24)

// Both POST, as before.
const jobCount = useFrappeGetCall(
	() => (query.value ? JOB_COUNT : null),
	() => query.value ?? undefined,
	undefined,
	undefined,
	'POST'
)
const totalCount = computed(() => jobCount.data.value?.message ?? null)

// The first page is cached; Load More appends the pages after it.
const morePages = ref([])
const lastPageFull = ref(true)
const loadingMore = ref(false)
let pagingRun = 0

const firstPage = useFrappeGetCall(
	() => (query.value ? JOBS : null),
	() => ({ ...query.value, start: 0, page_length: pageLength.value }),
	undefined,
	{ persist: true },
	'POST'
)

const rows = computed(() => [
	...(firstPage.data.value?.message ?? []),
	...morePages.value,
])
const hasNextPage = computed(() =>
	morePages.value.length
		? lastPageFull.value
		: rows.value.length === pageLength.value
)
const loading = computed(
	() => firstPage.isValidating.value || loadingMore.value
)

// New filters, a new page length or a refetch start the list over.
watch([query, pageLength, firstPage.data], () => {
	pagingRun++
	morePages.value = []
	loadingMore.value = false
})

const loadMore = async () => {
	const run = ++pagingRun
	loadingMore.value = true
	try {
		const { message } = await call.post(JOBS, {
			...query.value,
			start: rows.value.length,
			page_length: pageLength.value,
		})
		if (run !== pagingRun) return
		morePages.value = [...morePages.value, ...message]
		lastPageFull.value = message.length === pageLength.value
	} finally {
		if (run === pagingRun) loadingMore.value = false
	}
}

const setFiltersFromURL = () => {
	let queries = new URLSearchParams(location.search)
	if (queries.has('type')) {
		jobType.value = queries.get('type')
	}
	if (queries.has('work_mode')) {
		workMode.value = queries.get('work_mode')
	}
}

const clearFilters = () => {
	// Country and search are watched and reload on their own.
	const watchedChange = Boolean(country.value || searchQuery.value)
	jobType.value = null
	workMode.value = null
	country.value = null
	searchQuery.value = ''
	if (!watchedChange) updateJobs()
}

const updateJobs = () => {
	updateFilters()
	const next = {
		filters: { ...filters.value },
		or_filters: { ...orFilters.value },
	}
	const same = JSON.stringify(next) === JSON.stringify(query.value)
	query.value = next
	if (same) {
		firstPage.mutate()
		jobCount.mutate()
	}
	history.replaceState(
		{
			...history.state,
			jobFilters: { ...filters.value, search: searchQuery.value },
		},
		''
	)
}

const updateFilters = () => {
	filters.value.status = activeTab.value === 'Open' ? 'Open' : 'Closed'
	updateJobTypeFilter()
	updateWorkModeFilter()
	updateSearchQueryFilter()
	updateCountryFilter()
}

const updateJobTypeFilter = () => {
	if (jobType.value && jobType.value !== ' ') {
		filters.value.type = jobType.value
	} else {
		delete filters.value.type
	}
}

const updateWorkModeFilter = () => {
	if (workMode.value && workMode.value !== ' ') {
		filters.value.work_mode = workMode.value
	} else {
		delete filters.value.work_mode
	}
}

const updateSearchQueryFilter = () => {
	if (searchQuery.value) {
		orFilters.value = {
			job_title: ['like', `%${searchQuery.value}%`],
			company_name: ['like', `%${searchQuery.value}%`],
			location: ['like', `%${searchQuery.value}%`],
		}
	} else {
		orFilters.value = {}
	}
}

const updateCountryFilter = () => {
	if (country.value) {
		filters.value.country = country.value
	} else {
		delete filters.value.country
	}
}

watch(activeTab, () => {
	updateJobs()
})

// Watch, not a listener. TextInput emits on both input and change. One
// watcher, so clearing both in the same tick reloads once.
watch([country, searchQuery], () => {
	updateJobs()
})

// What lands in this list and how to start it, for the person who would fill it;
// learners keep the default wording.
const emptyState = computed(() => {
	if (!(user.data?.name && settings.data?.allow_job_posting && !readOnlyMode))
		return null
	switch (activeTab.value) {
		case 'Open':
			return {
				title: __('Post a job'),
				description: __(
					'Share openings with the people who learn on your site, from internships to full-time roles.'
				),
			}
		case 'Closed':
			return {
				title: __('No closed jobs'),
				description: __(
					'Jobs you close move here, so you keep a record of past openings.'
				),
			}
		default:
			return null
	}
})

const tabs = computed(() => {
	const tabsArray = [
		{
			label: __('Open'),
			value: 'Open',
		},
	]

	if (closedJobs.value || activeTab.value === 'Closed') {
		tabsArray.push({
			label: __('Closed'),
			value: 'Closed',
		})
	}

	return tabsArray
})

const jobTypes = computed(() => {
	return [
		{ label: ' ', value: ' ' },
		{ label: __('Full Time'), value: 'Full Time' },
		{ label: __('Part Time'), value: 'Part Time' },
		{ label: __('Contract'), value: 'Contract' },
		{ label: __('Freelance'), value: 'Freelance' },
	]
})

const workModes = computed(() => {
	return [
		{ label: ' ', value: ' ' },
		{ label: __('On-site'), value: 'On-site' },
		{ label: __('Hybrid'), value: 'Hybrid' },
		{ label: __('Remote'), value: 'Remote' },
	]
})

const breadcrumbs = computed(() => [
	{ label: __('Jobs'), route: { name: 'Jobs' } },
])

usePageMeta(() => {
	return {
		title: __('Jobs'),
		icon: brand.favicon,
	}
})
</script>
