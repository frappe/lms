<template>
	<HeaderButton
		data-testid="assessment-share"
		variant="subtle"
		icon="lucide-share-2"
		:label="__('Share')"
		@click="open = true"
	/>
	<Dialog v-model:open="open" :title="__('Share {0}').format(title || name)">
		<div
			class="mb-5 flex flex-col items-start border-b border-outline-gray-1 pb-5"
		>
			<h4 class="mb-2 text-sm text-ink-gray-6">{{ __('General access') }}</h4>
			<Select
				data-testid="assessment-general-access"
				:modelValue="info?.general_access"
				:options="GENERAL_ACCESS"
				:disabled="!canShare"
				variant="outline"
				:aria-label="__('General access')"
				@update:modelValue="(value) => save({ general_access: value })"
			/>
		</div>
		<h4 class="mb-2 text-sm text-ink-gray-6">{{ __('People') }}</h4>
		<FormControl
			v-if="canShare"
			v-model:query="query"
			type="combobox"
			variant="outline"
			:placeholder="__('Add people')"
			:aria-label="__('Add people')"
			:options="candidates"
			:filterable="false"
			:loading="search.isValidating"
			:modelValue="null"
			@update:modelValue="add"
		>
			<template #suffix><span /></template>
			<template #item-prefix="{ item }">
				<Avatar :image="item.image" :label="item.label" size="sm" />
			</template>
		</FormControl>
		<ul class="mt-5 flex max-h-64 flex-col gap-3 overflow-y-auto">
			<li
				v-for="person in people"
				:key="person.username"
				data-testid="assessment-shared-person"
				class="flex items-center gap-2.5"
			>
				<Avatar
					:image="person.user_image || ''"
					:label="person.full_name"
					size="xl"
				/>
				<div class="min-w-0 flex-1">
					<p class="truncate text-base-medium text-ink-gray-9">
						{{ person.full_name }}
					</p>
					<p class="mt-1 truncate text-xs text-ink-gray-6">
						{{ person.username }}
					</p>
				</div>
				<Select
					:modelValue="person.access"
					:options="ACCESS_LEVELS"
					:disabled="!canShare"
					variant="ghost"
					:aria-label="__('Access for {0}').format(person.full_name)"
					@update:modelValue="(access) => setPerson(person.username, access)"
				/>
				<Button
					v-if="canShare"
					variant="ghost"
					icon="lucide-x"
					:aria-label="__('Remove {0}').format(person.full_name)"
					@click="setPerson(person.username, null)"
				/>
			</li>
			<li v-if="!people.length" class="text-base text-ink-gray-6">
				{{ __('Not shared with anyone yet.') }}
			</li>
		</ul>
	</Dialog>
</template>

<script setup lang="ts">
import { Avatar, Button, Dialog, FormControl, Select, toast } from 'frappe-ui'
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useFrappeGetCall, useFrappePostCall, useFrappeMutation } from '@/data'
import { watchDebounced } from '@vueuse/core'
import HeaderButton from '@/components/HeaderButton.vue'
import { resourceErrorMessage } from '@/utils/resource'
import type {
	AssessmentAccess,
	AssessmentDoctype,
	ShareAccessLevel,
	SharedPerson,
} from '@/types'

/** Share an assessment with staff, as the suite's Share dialog does. */
const props = defineProps<{
	doctype: AssessmentDoctype
	name: string
	title?: string
}>()

const STAFF_ROLES = ['LMS Instructor', 'LMS Evaluator', 'Moderator']
const GENERAL_ACCESS = [
	{ value: 'Restricted', label: __('Restricted'), icon: 'lucide-lock' },
	{
		value: 'All staff',
		label: __('All staff in the organisation'),
		icon: 'lucide-users',
	},
]
const ACCESS_LEVELS = [
	{ value: 'read', label: __('Can view') },
	{ value: 'write', label: __('Can edit') },
]

const open = ref(false)
const query = ref('')

// The search box's text, taken once typing settles.
const searchText = ref('')

// Both refetch on every open: the key goes from null back to the method.
const access = useFrappeGetCall<{ message: AssessmentAccess }>(
	() => (open.value ? 'lms.lms.access.assessment.get_assessment_access' : null),
	() => ({ doctype: props.doctype, name: props.name })
)
const { call: setAccess } = useFrappePostCall<{ message: AssessmentAccess }>(
	'lms.lms.access.assessment.set_assessment_access'
)
const search = reactive(
	useFrappeGetCall<{
		message: { value: string; label: string; user_image?: string }[]
	}>(
		() =>
			open.value ? 'lms.lms.users.people_search.search_users_by_role' : null,
		() => ({ txt: searchText.value, roles: JSON.stringify(STAFF_ROLES) }),
		undefined,
		undefined,
		'POST'
	)
)

const info = computed(() => access.data.value?.message)
const people = computed<SharedPerson[]>(() => info.value?.people || [])
const canShare = computed(() => Boolean(info.value?.can_share))
const candidates = computed(() =>
	(search.data?.message || [])
		.filter((user) => !people.value.some((p) => p.username === user.value))
		.map((user) => ({
			value: user.value,
			label: user.label,
			image: user.user_image || '',
		}))
)

watch(open, (isOpen) => {
	if (!isOpen) return
	query.value = ''
	searchText.value = ''
})
watchDebounced(query, () => (searchText.value = query.value), {
	debounce: 300,
})

function save(changes: {
	general_access?: string
	people?: { username: string; access: ShareAccessLevel }[]
}) {
	const params = {
		doctype: props.doctype,
		name: props.name,
		general_access: changes.general_access ?? info.value?.general_access,
		people:
			changes.people ??
			people.value.map((p) => ({ username: p.username, access: p.access })),
	}
	accessSave.run(params)
}

const accessSave = useFrappeMutation({
	run: (params: Parameters<typeof setAccess>[0]) => setAccess(params),
	onSuccess: (body) => void access.mutate(body, { revalidate: false }),
	onError: (error) => toast.error(resourceErrorMessage(error)),
})

function setPerson(username: string, level: ShareAccessLevel | null) {
	const others = people.value
		.filter((p) => p.username !== username)
		.map((p) => ({ username: p.username, access: p.access }))
	save({ people: level ? [...others, { username, access: level }] : others })
}

async function add(username: string | null) {
	if (!username) return
	// the combobox writes the pick into the box after this; empty it for the next
	await nextTick()
	query.value = ''
	setPerson(username, 'read')
}
</script>
