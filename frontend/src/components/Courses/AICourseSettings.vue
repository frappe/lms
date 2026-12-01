<template>
	<CourseForm :course="course">
		<template v-if="ai">
			<SettingsGroup :title="__('Who it is for')" icon="lucide-users">
				<SettingRow
					:label="__('Who can join')"
					:summary="__('Or only the people you add')"
				>
					<template #control>
						<FormControl
							type="select"
							variant="outline"
							class="w-full sm:w-52"
							:aria-label="__('Who can join')"
							:options="[
								{ label: __('Everyone signed in'), value: 1 },
								{ label: __('Only people you add'), value: 0 },
							]"
							:modelValue="ai.assign_everyone ? 1 : 0"
							@update:modelValue="(v: string | number) => save({ assign_everyone: Number(v) })"
						/>
					</template>
					<MultiLink
						v-if="!ai.assign_everyone"
						v-model="audience"
						doctype="User"
						variant="outline"
						class="w-full"
						:placeholder="__('Add people')"
						@change="save({ audience })"
					/>
				</SettingRow>
				<SettingRow
					:label="__('Due date')"
					:summary="__('When they should finish by')"
				>
					<template #control>
						<FormControl
							type="date"
							variant="outline"
							class="w-full sm:w-52"
							:aria-label="__('Due date')"
							:modelValue="ai.due_date"
							@update:modelValue="(v: string) => save({ due_date: v || null })"
						/>
					</template>
				</SettingRow>
				<SettingRow
					:label="__('Repeats')"
					:summary="__('Ask them to take it again')"
				>
					<template #control>
						<FormControl
							type="select"
							variant="outline"
							class="w-full sm:w-52"
							:aria-label="__('Repeats')"
							:options="[
								{ label: __('Never'), value: 'Once' },
								{ label: __('Every year'), value: 'Yearly' },
							]"
							:modelValue="ai.recurrence"
							@update:modelValue="(v: string) => save({ recurrence: v })"
						/>
					</template>
				</SettingRow>
			</SettingsGroup>

			<SettingsGroup :title="__('Teaching')" icon="lucide-sparkles">
				<SettingSwitch
					:label="__('Start with the AI tutor')"
					:summary="__('Teaches only what each learner lacks')"
					:modelValue="Boolean(ai.tutor_first)"
					@update:modelValue="(on: boolean) => save({ tutor_first: on ? 1 : 0 })"
				/>
				<SettingRow
					:label="__('Key ideas')"
					:summary="__('Rebuild the plan to use a new number')"
				>
					<template #control>
						<FormControl
							type="select"
							variant="outline"
							class="w-full sm:w-24"
							:aria-label="__('Key ideas')"
							:options="keyIdeaOptions"
							:modelValue="ai.key_ideas"
							@update:modelValue="(v: string) => save({ key_ideas: Number(v) })"
						/>
					</template>
				</SettingRow>
			</SettingsGroup>

			<SettingsGroup :title="__('Passing')" icon="lucide-target">
				<SettingSwitch
					:label="__('Passing percentage')"
					:summary="__('Average of the role-plays and quiz')"
					:modelValue="Boolean(ai.require_passing_score)"
					@update:modelValue="(on: boolean) => save({ require_passing_score: on ? 1 : 0 })"
				/>
				<SettingRow
					v-if="ai.require_passing_score"
					:label="__('At least')"
					:summary="__('Out of 100')"
				>
					<template #control>
						<FormControl
							type="number"
							variant="outline"
							class="w-full sm:w-24"
							:aria-label="__('Passing percentage')"
							:min="1"
							:max="100"
							:modelValue="ai.passing_score"
							@change="(e: Event) => save({ passing_score: Number((e.target as HTMLInputElement).value) })"
						/>
					</template>
				</SettingRow>
				<SettingSwitch
					:label="__('Confirm they understood')"
					:summary="__('They agree to a short statement')"
					:modelValue="Boolean(ai.require_acknowledgement)"
					@update:modelValue="(on: boolean) => save({ require_acknowledgement: on ? 1 : 0 })"
				/>
				<SettingField
					v-if="ai.require_acknowledgement"
					type="textarea"
					:label="__('What they agree to')"
					:modelValue="ai.acknowledgement_text"
					@change="(e: Event) => save({ acknowledgement_text: (e.target as HTMLTextAreaElement).value })"
				/>
				<SettingSwitch
					:label="__('Sign-off in person')"
					:summary="__('Someone checks it with them')"
					:modelValue="Boolean(ai.require_sign_off)"
					@update:modelValue="(on: boolean) => save({ require_sign_off: on ? 1 : 0 })"
				/>
			</SettingsGroup>
		</template>
	</CourseForm>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { call, FormControl, toast } from 'frappe-ui'
import CourseForm from '@/pages/Courses/CourseForm.vue'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingSwitch from '@/components/InlineEdit/SettingSwitch.vue'
import SettingField from '@/components/InlineEdit/SettingField.vue'
import MultiLink from '@/components/Controls/MultiLink.vue'
import { injectCourseForm } from '@/composables/useRecordForm'
import type { CourseDetails, Resource } from '@/types'

/** Settings of a course built with AI: develop's course settings, then the AI's own. */
const props = defineProps<{ course: Resource<CourseDetails | null> }>()

const ai = ref<Record<string, any> | null>(null)

const keyIdeaOptions = Array.from({ length: 10 }, (_, i) => ({
	label: String(i + 3),
	value: i + 3,
}))

const audience = computed<string[]>({
	get: () => ai.value?.audience || [],
	set: (users) => {
		if (ai.value) ai.value.audience = users
	},
})

const load = async () => {
	ai.value = await call('lms.lms.ai.api.get_ai_course', {
		course: props.course.data?.name,
	})
}

// Each change saves as it is made, as the settings above it do once saved.
const save = async (values: Record<string, unknown>) => {
	if (!ai.value) return
	Object.assign(ai.value, values)
	try {
		ai.value = await call('lms.lms.ai.api.save_ai_course', {
			course: props.course.data?.name,
			values,
		})
		keepFormInStep(values)
	} catch (err) {
		toast.error((err as Error).message)
		load()
	}
}

// The course settings above save the whole course as the form loaded it. What was saved here
// goes into the form's copy too, so its next save does not put the old values back.
const form = injectCourseForm()
const keepFormInStep = (values: Record<string, unknown>) => {
	const doc = form?.resource.doc as Record<string, unknown> | null | undefined
	if (!doc) return
	for (const [field, value] of Object.entries(values))
		doc[field] =
			field === 'audience'
				? (value as string[]).map((user) => ({ user }))
				: value
}

onMounted(load)
</script>
