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
		<div v-else class="grid grid-cols-1 lg:grid-cols-2 gap-5 mt-5">
			<BooleanSwitch
				size="sm"
				:label="__('Student')"
				:description="
					__('Access courses, join batches, and track learning progress')
				"
				v-model="lms_student"
				@update:modelValue="saveRole('lms_student')"
			/>
			<BooleanSwitch
				size="sm"
				:label="__('Course Creator')"
				:description="__('Build and manage courses, chapters, and lessons')"
				v-model="course_creator"
				@update:modelValue="saveRole('course_creator')"
			/>
			<BooleanSwitch
				size="sm"
				:label="__('Evaluator')"
				:description="__('Manage batches, review and grade submissions')"
				v-model="batch_evaluator"
				@update:modelValue="saveRole('batch_evaluator')"
			/>
			<BooleanSwitch
				size="sm"
				:label="__('Moderator')"
				:description="__('Oversee all users, content, and system settings')"
				v-model="moderator"
				@update:modelValue="saveRole('moderator')"
			/>
		</div>
	</div>
</template>
<script setup>
import { call, createResource, toast } from 'frappe-ui'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import { ref, watch } from 'vue'
import { convertToTitleCase } from '@/utils'
import { resourceErrorMessage } from '@/utils/resource'

const moderator = ref(false)
const course_creator = ref(false)
const batch_evaluator = ref(false)
const lms_student = ref(false)
const readOnlyMode = window.read_only_mode

const props = defineProps({
	profile: {
		type: Object,
		required: true,
	},
})

const roles = createResource({
	url: 'lms.lms.utils.get_roles',
	makeParams(values) {
		return {
			name: values.member,
		}
	},
	onSuccess(data) {
		let roles = [
			'moderator',
			'course_creator',
			'batch_evaluator',
			'lms_student',
		]
		for (let role of roles) {
			if (data[role]) eval(role).value = true
		}
	},
})

watch(
	() => props.profile,
	(newValue) => {
		roles.reload({
			member: newValue.data?.name,
		})
	},
	{ immediate: true }
)

// Roles with a save in flight. A toggle made meanwhile is undone, so a failed
// save always reverts to the value the server still holds.
const savingRoles = new Set()

const saveRole = async (role) => {
	const field = eval(role)
	const value = field.value
	if (savingRoles.has(role)) {
		field.value = !value
		return
	}
	const roleName =
		role == 'lms_student'
			? 'LMS Student'
			: convertToTitleCase(role.split('_').join(' '))

	savingRoles.add(role)
	try {
		await call('lms.lms.api.save_role', {
			user: props.profile.data?.name,
			role: roleName,
			value: value,
		})
	} catch (error) {
		field.value = !value
		toast.error(resourceErrorMessage(error, __('Could not update the role')))
		return
	} finally {
		savingRoles.delete(role)
	}
	toast.success(__('Role updated successfully'))
}
</script>
