<template>
	<FormShell
		:title="isEdit ? __('Edit Member') : __('New Member')"
		size="lg"
		:message="refusal"
		@close="close"
	>
		<template #default>
			<div data-testid="member-fields" class="space-y-4">
				<FormControl
					v-model="member.email"
					:label="__('Email')"
					placeholder="jane@doe.com"
					type="email"
					:required="!isEdit"
					:disabled="isEdit"
					@keyup.enter="submit()"
				/>
				<div v-if="!isEdit" class="flex items-center gap-3">
					<FormControl
						v-model="member.first_name"
						:label="__('First Name')"
						:placeholder="__('Jane')"
						type="text"
						class="w-full"
					/>
					<FormControl
						v-model="member.last_name"
						:label="__('Last Name')"
						:placeholder="__('Doe')"
						type="text"
						class="w-full"
					/>
				</div>
				<div class="flex flex-col gap-2">
					<div class="text-p-sm-medium text-ink-gray-7">
						{{ __('Roles') }}
					</div>
					<SkeletonOverlay :active="memberFetch.loading && !memberFetch.data">
						<template #skeleton>
							<FormSkeleton :fields="0" :switches="4" :columns="2" />
						</template>
						<RoleSwitches
							:model-value="roles"
							@toggle="(key, value) => (roles[key] = value)"
						/>
					</SkeletonOverlay>
				</div>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				data-testid="member-save"
				:label="isEdit ? __('Save') : __('Create')"
				variant="solid"
				:loading="submitting"
				:disabled="isEdit && !memberRow"
				@click="submit()"
			/>
		</template>
	</FormShell>
</template>
<script setup lang="ts">
import { call, createResource, FormControl, toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { computed, inject, onMounted, reactive, ref, watch } from 'vue'
import { useTelemetry } from '@framework/ui/telemetry/index'
import RoleSwitches from '@/components/Controls/RoleSwitches.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'
import SkeletonOverlay from '@/components/Skeletons/SkeletonOverlay.vue'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import { useFormRoute } from '@/composables/useFormRoute'
import { notifyMembersChanged } from '@/stores/members'
import {
	ROLE_ROWS,
	noRoles,
	rolesFrom,
	setMemberRoles,
	setNewMemberRoles,
} from '@/components/Settings/Members/members'
import { cleanError } from '@/utils'
import type { Resource, SessionUser } from '@/types'

type MemberRow = { name: string; email: string; roles?: string[] }

const props = defineProps<{ memberID: string }>()

const user = inject<SessionUser>('$user')!
const { capture } = useTelemetry()

// House style for a route that serves both create and edit
// (`/job-opening/:jobName/edit`, JobForm.vue:147-149).
const isEdit = computed(() => props.memberID !== 'new')

// Only reached on a deep link or a reload — opened from Members.vue this pops
// back to whatever page the settings dialog was floating over (useFormRoute.ts).
// Settings itself is that dialog and has no address, so a URL that arrives here
// cold has nothing settings-shaped to be sent back to.
//
// The You page, then: it is the phone's account surface, it is a real route on
// every viewport, and it is the nearest thing left to the page this form used
// to close onto. Home would work too and says less.
const { close } = useFormRoute({ name: 'MobileYou' })

// A URL skips the settings surface that gates Members.vue's Add button, so this
// form gates itself. `is_moderator` alone, deliberately: get_members and
// set_member_roles both `frappe.only_for(MODERATOR_ROLES)`, which is the real
// boundary; this only spares the user a refused request.
const refusal = computed(() => {
	if ((window as Window & { read_only_mode?: boolean }).read_only_mode)
		return __('This site is in read-only mode.')
	if (!user.data?.is_moderator)
		return __('You are not permitted to manage members.')
	return ''
})

const member = reactive({
	email: '',
	first_name: '',
	last_name: '',
})

const roles = reactive(noRoles())

const initialRoles = reactive({ ...roles })
const submitting = ref(false)

// C4 — edit mode used to be seeded from the row Members.vue already held in
// memory, which on a cold deep link does not exist.
//
// get_member, not the get_members list endpoint: that one hard-filters
// `enabled = 1` and pages at MEMBERS_PAGE_LENGTH, so a disabled member, or one
// whose address is a substring of more than a page of other members', never
// came back — and the form sat with Save permanently disabled and nothing on
// screen saying why.
const memberFetch = createResource({
	url: 'lms.lms.users.members.get_member',
	method: 'GET',
	makeParams() {
		return { member: props.memberID }
	},
	auto: false,
}) as unknown as Resource<MemberRow | null>

onMounted(() => {
	if (isEdit.value && !refusal.value) memberFetch.fetch()
})

const memberRow = computed<MemberRow | null>(() =>
	isEdit.value ? memberFetch.data ?? null : null
)

// `immediate` matters: the modal's watcher only ran when the dialog opened, and
// a route component is already open by the time it mounts.
watch(
	memberRow,
	(found) => {
		if (found) member.email = found.email ?? ''
		Object.assign(roles, rolesFrom(found?.roles))
		Object.assign(initialRoles, roles)
	},
	{ immediate: true }
)

// Stands in for the modal's `created`/`updated` emits: a route component has no
// parent listening. A signal rather than the parent's resource, because that
// resource cannot be cached — see the note in @/stores/members. Nobody is
// listening on a phone deep link, which is correct: Members.vue fetches on
// mount.
const reloadMembers = () => {
	notifyMembersChanged()
}

const errorMessage = (err: FrappeResourceError, fallback: string): string =>
	cleanError(err.messages?.[0]) || fallback

const addMember = async () => {
	if (!member.email?.trim()) {
		toast.error(__('Email is required'))
		return
	}

	submitting.value = true
	try {
		const created = await call('lms.lms.users.members.add_member', {
			email: member.email.trim(),
			first_name: member.first_name.trim() || undefined,
			last_name: member.last_name.trim() || undefined,
		})

		if (ROLE_ROWS.some((row) => roles[row.key]))
			await setNewMemberRoles(created.name, roles)

		capture('user_added')
		toast.success(__('Member added successfully'))
		reloadMembers()
		close()
	} catch (err: any) {
		toast.error(errorMessage(err, __('Unable to add member')))
	} finally {
		submitting.value = false
	}
}

const saveRoles = async () => {
	submitting.value = true
	try {
		if (ROLE_ROWS.some((row) => roles[row.key] !== initialRoles[row.key]))
			await setMemberRoles(props.memberID, roles)

		toast.success(__('Member updated'))
		reloadMembers()
		close()
	} catch (err: any) {
		toast.error(errorMessage(err, __('Unable to update member')))
	} finally {
		submitting.value = false
	}
}

const submit = () => {
	if (refusal.value || submitting.value) return
	// Edit mode before the row lands would send switches that never saw the
	// member's roles and strip every role they hold; the button is disabled for
	// the same reason.
	if (isEdit.value && !memberRow.value) return
	return isEdit.value ? saveRoles() : addMember()
}
</script>
