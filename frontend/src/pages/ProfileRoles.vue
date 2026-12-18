<template>
	<div class="mt-7">
		<h2 class="mb-3 text-md font-semibold text-ink-gray-9">
			{{ __('Settings') }}
		</h2>
		<div
			v-if="readOnlyMode"
			class="flex items-center gap-x-2 text-sm text-ink-gray-7 bg-surface-gray-1 px-3 py-2 rounded-5 w-full text-center"
		>
			<span class="lucide-circle-alert size-4" />
			<span>
				{{ __('You cannot change the roles in read-only mode.') }}
			</span>
		</div>
		<FormSkeleton
			v-else-if="!rolesResource.data && !rolesResource.error"
			:fields="0"
			:switches="4"
			:columns="2"
			class="mt-5"
		/>
		<RoleSwitches v-else class="mt-5" :model-value="roles" @toggle="onToggle" />
		<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	</div>
</template>
<script setup lang="ts">
import { call, createResource, toast } from 'frappe-ui'
import { reactive, watch } from 'vue'
import RoleSwitches from '@/components/Controls/RoleSwitches.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import {
	ROLE_ROWS,
	noRoles,
	type MemberRoleKey,
} from '@/components/Settings/Members/members'
import { resourceErrorMessage } from '@/utils/resource'

const roles = reactive(noRoles())
// Roles with a save in flight. A second toggle waits for the first save, so a
// failed save always reverts to the value the server still holds.
const savingRoles = new Set<MemberRoleKey>()
const readOnlyMode = window.read_only_mode

const props = defineProps<{
	profile: { data?: { name?: string } }
}>()

const rolesResource = createResource({
	url: 'lms.lms.utils.get_roles',
	makeParams(values: { member?: string }) {
		return {
			name: values.member,
		}
	},
	onSuccess(data: Record<string, boolean>) {
		for (const row of ROLE_ROWS) roles[row.key] = Boolean(data[row.key])
	},
})

const loadingAnnouncement = useLoadingAnnouncement(
	() => !rolesResource.data && !rolesResource.error,
	() => (rolesResource.data ? __('Roles loaded') : '')
)

watch(
	() => props.profile,
	(newValue) => {
		rolesResource.reload({
			member: newValue.data?.name,
		})
	},
	{ immediate: true }
)

const onToggle = async (key: MemberRoleKey, value: boolean) => {
	const row = ROLE_ROWS.find((r) => r.key === key)
	if (!row || savingRoles.has(key)) return
	savingRoles.add(key)
	roles[key] = value
	try {
		await call('lms.lms.api.save_role', {
			user: props.profile.data?.name,
			role: row.role,
			value,
		})
	} catch (error) {
		roles[key] = !value
		toast.error(resourceErrorMessage(error, __('Could not update the role')))
		return
	} finally {
		savingRoles.delete(key)
	}
	toast.success(__('Role updated successfully'))
}
</script>
