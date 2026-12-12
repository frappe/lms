<template>
	<Dialog
		v-model:open="show"
		:title="isEdit ? __('Edit Member') : __('New Member')"
		size="lg"
		:actions="[
			{
				label: isEdit ? __('Save') : __('Create'),
				variant: 'solid',
				onClick: ({ close }: any) => submit(close),
			},
		]"
	>
		<template #default>
			<div class="space-y-4">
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
					<RoleSwitches
						:model-value="roles"
						@toggle="(key, value) => (roles[key] = value)"
					/>
				</div>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { Dialog, FormControl, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import RoleSwitches from '@/components/Controls/RoleSwitches.vue'
import { computed, reactive, ref, watch } from 'vue'
import { cleanError } from '@/utils'
import {
	ROLE_ROWS,
	noRoles,
	rolesFrom,
	setMemberRoles,
	setNewMemberRoles,
} from '@/components/Settings/Members/members'

const show = defineModel<boolean>({ default: false })
const { call } = useFrappe()
const submitting = ref(false)

const props = defineProps<{
	defaultRoles?: string[]
	editMember?: { name: string; full_name?: string; roles?: string[] } | null
}>()

const emit = defineEmits<{
	created: [user: any]
	updated: []
}>()

const isEdit = computed(() => !!props.editMember)

const member = reactive({
	email: '',
	first_name: '',
	last_name: '',
})

const roles = reactive(noRoles())

const initialRoles = reactive({ ...roles })

const resetForm = () => {
	member.email = ''
	member.first_name = ''
	member.last_name = ''
	applyDefaultRoles()
}

const applyDefaultRoles = () => {
	for (const row of ROLE_ROWS) {
		roles[row.key] = props.defaultRoles?.includes(row.key) ?? false
	}
}

const loadMember = () => {
	member.email = props.editMember?.name ?? ''
	member.first_name = ''
	member.last_name = ''
	Object.assign(roles, rolesFrom(props.editMember?.roles))
	Object.assign(initialRoles, roles)
}

watch(show, (isOpen) => {
	if (!isOpen) return
	if (isEdit.value) loadMember()
	else resetForm()
})

const submit = (close?: () => void) => {
	if (submitting.value) return
	return isEdit.value ? saveRoles(close) : addMember(close)
}

const addMember = async (close?: () => void) => {
	if (!member.email?.trim()) {
		toast.error(__('Email is required'))
		return
	}

	submitting.value = true
	try {
		const { message: user } = await call.post(
			'lms.lms.users.members.add_member',
			{
				email: member.email.trim(),
				first_name: member.first_name.trim() || undefined,
				last_name: member.last_name.trim() || undefined,
			}
		)

		if (ROLE_ROWS.some((row) => roles[row.key]))
			await setNewMemberRoles(user.name, roles)

		toast.success(__('Member added successfully'))
		emit('created', user)
		resetForm()
		close?.()
	} catch (err: any) {
		toast.error(cleanError(err.messages?.[0]) || __('Unable to add member'))
	} finally {
		submitting.value = false
	}
}

const saveRoles = async (close?: () => void) => {
	if (!props.editMember?.name) return

	submitting.value = true
	try {
		if (ROLE_ROWS.some((row) => roles[row.key] !== initialRoles[row.key]))
			await setMemberRoles(props.editMember.name, roles)

		toast.success(__('Member updated'))
		emit('updated')
		close?.()
	} catch (err: any) {
		toast.error(cleanError(err.messages?.[0]) || __('Unable to update member'))
	} finally {
		submitting.value = false
	}
}
</script>
