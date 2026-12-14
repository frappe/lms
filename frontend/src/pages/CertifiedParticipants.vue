<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		:rows="rows"
		:total-count="memberCount"
		:loading="participantsLoading"
		:has-next-page="hasNextPage"
		row-key="key"
		v-model:page-length="pageLength"
		:empty-name="__('Certified Members')"
		empty-icon="lucide-badge-check"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="loadMoreParticipants"
	>
		<template v-if="emptyState" #empty-actions>
			<EmptyStateActions
				list="certified_participants"
				:create-label="__('New Course')"
				docs="https://docs.frappe.io/learning/issue-a-certificate"
				@create="newCourseFromEmptyState"
			/>
		</template>

		<template #actions>
			<Button :route="{ name: 'Courses', query: { certification: true } }">
				<template #prefix>
					<span class="lucide-graduation-cap size-4" />
				</template>
				{{ __('Get Certified') }}
			</Button>
		</template>

		<template #name>
			{{ __('{0} Certified Members').format(memberCount) }}
		</template>

		<template #filters>
			<FormControl
				v-model="nameFilter"
				:placeholder="__('Search')"
				:aria-label="__('Search')"
				type="text"
			>
				<template #prefix>
					<span class="lucide-search size-4 text-ink-gray-5" />
				</template>
			</FormControl>
			<ClearableCombobox
				v-if="categoryOptions.length"
				v-model="currentCategory"
				:options="categoryOptions.filter((c) => c.value)"
				:placeholder="__('Category')"
				:ariaLabel="__('Category')"
				@update:modelValue="updateParticipants()"
			/>
			<ToggleFilter
				:modelValue="openToWork"
				:label="__('Open to Work')"
				@update:modelValue="setOpenToWork"
			/>
			<ToggleFilter
				:modelValue="hiring"
				:label="__('Hiring')"
				@update:modelValue="setHiring"
			/>
		</template>

		<template #card-skeleton>
			<CardSkeleton image :lines="1" />
		</template>

		<template #card="{ row }">
			<component
				:is="row.username ? 'router-link' : 'div'"
				:to="profileRoute(row.username, 'ProfileAbout')"
				class="flex flex-col rounded-6 border p-3 text-ink-gray-9"
				:class="
					row.username ? 'cursor-pointer hover:border-outline-gray-3' : ''
				"
			>
				<div class="flex items-center gap-x-4 mb-4">
					<UserAvatar :user="row" size="2xl" />
					<div class="flex flex-col">
						<div class="line-clamp-1 font-semibold">
							{{ row.full_name }}
						</div>
						<div v-if="row.headline" class="line-clamp-1 text-sm leading-5">
							{{ row.headline }}
						</div>
					</div>
				</div>
				<div class="mt-auto space-y-2 text-ink-gray-7">
					<div>
						<Badge size="lg">
							<template #prefix>
								<span class="lucide-graduation-cap size-3" />
							</template>
							{{
								row.certificate_count > 1
									? __('{0} certificates').format(row.certificate_count)
									: __('1 certificate')
							}}
						</Badge>
					</div>
					<div class="flex items-center gap-x-1">
						<span class="lucide-calendar me-1 h-4 w-4" />
						<span>{{ dayjs(row.issue_date).format('DD MMM YYYY') }}</span>
					</div>
				</div>
			</component>
		</template>
	</ListPage>
</template>
<script setup>
import { Badge, Button, FormControl, usePageMeta } from 'frappe-ui'
import { useFrappe, useFrappeGetCall, useFrappeInfiniteCall } from '@/data'
import ClearableCombobox from '@/components/Controls/ClearableCombobox.vue'
import ToggleFilter from '@/components/Controls/ToggleFilter.vue'
import { computed, inject, onMounted, ref, watch } from 'vue'
import { sessionStore } from '../stores/session'
import { useRouter } from 'vue-router'
import { setFormSource } from '@/composables/formTracking'
import UserAvatar from '@/components/UserAvatar.vue'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import EmptyStateActions from '@/components/EmptyStateActions.vue'
import { profileRoute } from '@/utils/routes'
import CardSkeleton from '@/components/Skeletons/CardSkeleton.vue'

const filters = ref({})
const currentCategory = ref('')
const nameFilter = ref('')
const openToWork = ref(false)
const hiring = ref(false)
const { brand } = sessionStore()
const memberCount = ref(0)
const dayjs = inject('$dayjs')
const user = inject('$user')
const router = useRouter()

// Learners keep the default wording and the Get Certified button above.
const emptyState = computed(() => {
	// The same people canCreateCourse allows; importing it drags in the router.
	if (window.read_only_mode) return null
	if (!user.data?.is_instructor && !user.data?.is_moderator) return null
	return {
		title: __('No one is certified yet'),
		description: __(
			'Learners who finish a course with a certificate show up here. Add one to a course to begin.'
		),
	}
})

function newCourseFromEmptyState() {
	setFormSource('empty_state')
	router.push({ name: 'NewCourse' })
}

onMounted(() => {
	setFiltersFromQuery()
	updateParticipants()
	// TextInput emits on input and change; watched after query hydration to avoid a refetch.
	watch(nameFilter, () => updateParticipants())
})

// Set by updateParticipants; null until the query params are read on mount.
const query = ref(null)
const pageLength = ref(24)
const {
	rows: participants,
	isFetching: participantsLoading,
	hasMore: hasNextPage,
	loadMore: loadMoreParticipants,
} = useFrappeInfiniteCall({
	method: 'lms.lms.certificates.directory.get_certified_participants',
	params: () => query.value,
	pageLength,
	persist: true,
	post: true,
})

// get_certified_participants pops `member`, so no row carries a `name` and
// ListPage's default row key would be "undefined" for every card. `username` is
// unique on User, but Frappe leaves it blank when it collides, so fall back to
// the position to keep the keys distinct.
const rows = computed(() =>
	participants.value.map((participant, index) => ({
		...participant,
		key: participant.username ? `u:${participant.username}` : `i:${index}`,
	}))
)

const { call } = useFrappe()
const getMemberCount = () => {
	call
		.post('lms.lms.certificates.directory.get_count_of_certified_members', {
			filters: filters.value,
		})
		.then(({ message }) => {
			memberCount.value = message
		})
}

const setOpenToWork = (value) => {
	openToWork.value = value
	updateParticipants()
}

const setHiring = (value) => {
	hiring.value = value
	updateParticipants()
}

const categories = useFrappeGetCall(
	() =>
		user.data
			? 'lms.lms.certificates.directory.get_certification_categories'
			: null,
	undefined,
	undefined,
	{ persist: true }
)
const categoryOptions = computed(() => {
	const rows = categories.data.value?.message
	return rows ? [{ label: __(' '), value: ' ' }, ...rows] : []
})

const updateParticipants = () => {
	updateFilters()
	getMemberCount()
	setQueryParams()

	query.value = { filters: filters.value }
}

const updateFilters = () => {
	filters.value = {
		...(currentCategory.value?.trim() && {
			category: currentCategory.value,
		}),
		...(nameFilter.value && {
			member_name: ['like', `%${nameFilter.value}%`],
		}),
		...(openToWork.value && {
			open_to_work: true,
		}),
		...(hiring.value && {
			hiring: true,
		}),
	}
}

const setQueryParams = () => {
	let queries = new URLSearchParams(location.search)
	let filterKeys = {
		category: currentCategory.value,
		name: nameFilter.value,
		'open-to-work': openToWork.value,
		hiring: hiring.value,
	}

	Object.keys(filterKeys).forEach((key) => {
		if (filterKeys[key] && hasValue(filterKeys[key])) {
			queries.set(key, filterKeys[key])
		} else {
			queries.delete(key)
		}
	})
	history.replaceState(
		{},
		'',
		`${location.pathname}${queries.size > 0 ? `?${queries.toString()}` : ''}${
			location.hash
		}`
	)
}

const hasValue = (value) => {
	if (typeof value === 'string') {
		return value.trim() !== ''
	}
	return true
}

const setFiltersFromQuery = () => {
	let queries = new URLSearchParams(location.search)
	nameFilter.value = queries.get('name') || ''
	currentCategory.value = queries.get('category') || ''
	// Read the key setQueryParams writes; `open-to-opportunities` was never
	// written, so the filter could not survive a reload.
	openToWork.value = queries.get('open-to-work') === 'true'
	hiring.value = queries.get('hiring') === 'true'
}

const breadcrumbs = computed(() => [
	{
		label: __('Certified Members'),
		route: { name: 'CertifiedParticipants' },
	},
])

usePageMeta(() => {
	return {
		title: __('Certified Members'),
		icon: brand.favicon,
	}
})
</script>
