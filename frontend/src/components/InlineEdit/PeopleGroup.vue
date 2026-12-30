<template>
	<SettingsGroup :title="__('People')" icon="lucide-users">
		<SettingRow
			:label="__('Owner')"
			:summary="__('Can do everything, including deleting.')"
		>
			<template #control>
				<Combobox
					v-model:query="ownerQuery"
					:modelValue="owner"
					:options="ownerOptions"
					trigger="button"
					variant="outline"
					class="w-60"
					:filterable="false"
					:loading="searchingOwners"
					:disabled="!canChangeOwner"
					:aria-label="__('Owner')"
					@update:open="(open: boolean) => open && searchOwners()"
					@update:modelValue="confirmOwner"
				/>
			</template>
		</SettingRow>
		<SettingRow
			v-for="member in members"
			:key="member"
			:label="nameOf(member)"
			:removeLabel="__('Remove {0}').format(nameOf(member))"
			@remove="setRoles(member, [])"
		>
			<template #control>
				<MultiSelect
					:modelValue="rolesOf(member)"
					:options="roleOptions(member)"
					:hideSearch="true"
					variant="outline"
					class="w-60"
					:aria-label="rolesName(member)"
					@update:modelValue="(roles) => setRoles(member, roles as PeopleRole[])"
				>
					<!-- Not MultiSelect's Clear All and Select All. -->
					<template #footer />
				</MultiSelect>
			</template>
		</SettingRow>
		<div class="-mx-2 px-2 py-3.5">
			<MultiLink
				:modelValue="members"
				doctype="User"
				:url="SEARCH_PEOPLE"
				:searchParams="{ doctype }"
				:transform="toPersonOptions"
				:placeholder="__('Search people')"
				:aria-label="__('Add someone')"
				class="w-fit"
				@update:modelValue="setMembers"
			>
				<template #prefix>
					<span class="lucide-plus size-4" aria-hidden="true" />
				</template>
				<template #summary>{{ __('Add someone') }}</template>
				<!-- No Clear: it would take everyone off at once. -->
				<template #footer><span /></template>
			</MultiLink>
		</div>
	</SettingsGroup>
</template>

<script setup lang="ts">
import { Combobox, dialog, MultiSelect, toast } from 'frappe-ui'
import { useFrappe, useFrappeGetCall } from '@/data'
import { useDebounceFn } from '@vueuse/core'
import { computed, inject, ref, watch } from 'vue'
import MultiLink from '@/components/Controls/MultiLink.vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import {
	roleDescription,
	roleLabel,
	ROLES,
	SEARCH_PEOPLE,
	withRoles,
	toPersonOptions,
	type PeopleDoctype,
	type PersonRow,
} from '@/utils/people'
import type { PeopleRole } from '@/types/lms/LMSRoleAssignment'
import type { SessionUser } from '@/types'

interface PersonDetails {
	name: string
	full_name?: string
	/** The People roles the server lets this person hold. */
	eligible_roles: PeopleRole[]
}

/** Who works on a course or batch: its owner, then each person and their roles. */
const props = defineProps<{
	doctype: PeopleDoctype
	name: string
	owner: string
}>()
const people = defineModel<PersonRow[]>({ required: true })

const user = inject<SessionUser>('$user')!
const { call } = useFrappe()
const details = ref<Record<string, PersonDetails>>({})
// change_owner saves straight away, so the owner is not form state.
const owner = ref(props.owner)
watch(
	() => props.owner,
	(value) => (owner.value = value)
)

const members = computed(() => [
	...new Set(people.value.map((row) => row.member)),
])
const canChangeOwner = computed(() =>
	Boolean(user.data?.can_manage_all_records || user.data?.name === owner.value)
)

async function load(users: string[]): Promise<void> {
	const missing = users.filter((each) => each && !details.value[each])
	if (!missing.length) return
	const { message: rows } = await call.post<{ message: PersonDetails[] }>(
		'lms.lms.users.people_search.get_people_details',
		{ users: missing, doctype: props.doctype }
	)
	details.value = {
		...details.value,
		...Object.fromEntries(rows.map((row) => [row.name, row])),
	}
}
watch(() => [owner.value, ...members.value], load, { immediate: true })

const nameOf = (member: string) => details.value[member]?.full_name ?? ''
const eligible = (member: string) =>
	ROLES[props.doctype].filter((role) =>
		details.value[member]?.eligible_roles.includes(role)
	)
const rolesOf = (member: string) =>
	ROLES[props.doctype].filter((role) =>
		people.value.some((row) => row.member === member && row.role === role)
	)

// An aria-label replaces the visible text, so it has to carry the roles held
const rolesName = (member: string) =>
	[
		__('Roles of {0}').format(nameOf(member)),
		rolesOf(member).map(roleLabel).join(', '),
	]
		.filter(Boolean)
		.join(': ')

// A role held before the person lost its site role stays listed, so it can be taken off.
const roleOptions = (member: string) =>
	ROLES[props.doctype].map((role) => {
		const allowed = eligible(member).includes(role)
		return {
			label: roleLabel(role),
			value: role,
			description: roleDescription(role, allowed),
			disabled: !allowed && !rolesOf(member).includes(role),
		}
	})

function setRoles(member: string, roles: PeopleRole[]): void {
	people.value = withRoles(people.value, member, roles)
}

// A new person starts in the first role their site roles allow.
async function setMembers(next: string[]): Promise<void> {
	const added = next.filter((member) => !members.value.includes(member))
	await load(added)
	let rows = people.value.filter((row) => next.includes(row.member))
	for (const member of added) {
		rows = withRoles(rows, member, eligible(member).slice(0, 1))
	}
	people.value = rows
}

const ownerQuery = ref('')
// The text last searched for; null until the picker first opens. A POST, as before.
const ownerSearchText = ref<string | null>(null)
const ownerSearch = useFrappeGetCall<{ message: Record<string, unknown>[] }>(
	() => (ownerSearchText.value === null ? null : SEARCH_PEOPLE),
	() => ({
		doctype: props.doctype,
		role: 'owner',
		txt: ownerSearchText.value,
	}),
	undefined,
	undefined,
	'POST'
)
const searchingOwners = ownerSearch.isValidating

function searchOwners(): void {
	if (ownerSearchText.value === ownerQuery.value) ownerSearch.mutate()
	else ownerSearchText.value = ownerQuery.value
}
watch(ownerQuery, useDebounceFn(searchOwners, 300))

const ownerOptions = computed(() => [
	{ label: nameOf(owner.value), value: owner.value },
	...toPersonOptions(ownerSearch.data.value?.message ?? []).filter(
		(hit) => hit.value !== owner.value
	),
])

function confirmOwner(next?: string | number | null): void {
	if (!next || next === owner.value) return
	const label =
		ownerOptions.value.find((option) => option.value === next)?.label || next
	dialog.confirm({
		title: __('Change owner'),
		message: __(
			'{0} will own this and can do everything, including deleting it. You keep your roles in People.'
		).format(label),
		actions: [
			{
				label: __('Change owner'),
				variant: 'solid',
				onClick: ({ close }: { close: () => void }) =>
					call
						.post<{ message: string }>(
							'lms.lms.users.people_search.change_owner',
							{ doctype: props.doctype, name: props.name, owner: next }
						)
						.then(({ message: saved }) => {
							owner.value = saved
							toast.success(__('Owner changed'))
							close()
						})
						.catch((error: { messages?: string[] }) =>
							toast.error(
								error.messages?.[0] || __('Could not change the owner')
							)
						),
			},
		],
	})
}
</script>
