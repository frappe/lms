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
			v-else-if="!props.profile.data?.roles"
			:fields="0"
			:switches="4"
			:columns="2"
			class="mt-5"
		/>
		<RoleSwitches v-else class="mt-5" :model-value="roles" @toggle="onToggle" />
	</div>
</template>
<script setup lang="ts">
import { toast } from 'frappe-ui'
import { reactive, watch } from 'vue'
import RoleSwitches from '@/components/Controls/RoleSwitches.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'
import {
	noRoles,
	rolesFrom,
	setMemberRoles,
	type MemberRoleKey,
} from '@/components/Settings/Members/members'
import { resourceErrorMessage } from '@/utils/resource'

const roles = reactive(noRoles())
// Roles with a save in flight. A second toggle waits for the first save, so a
// failed save always reverts to the value the server still holds.
const savingRoles = new Set<MemberRoleKey>()
const readOnlyMode = window.read_only_mode

const props = defineProps<{
	profile: { data?: { name?: string; roles?: string[] } }
}>()

// A Moderator, the only one shown this tab, gets every role of the profile.
watch(
	() => props.profile.data?.roles,
	(granted) => Object.assign(roles, rolesFrom(granted)),
	{ immediate: true }
)

const onToggle = async (key: MemberRoleKey, value: boolean) => {
	const name = props.profile.data?.name
	if (!name || savingRoles.has(key)) return
	savingRoles.add(key)
	roles[key] = value
	try {
		await setMemberRoles(name, roles)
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
