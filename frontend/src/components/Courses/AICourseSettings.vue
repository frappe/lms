<template>
	<CourseForm :course="course">
		<template v-if="doc">
			<SettingsGroup :title="__('Passing')" icon="lucide-target">
				<SettingSwitch
					:label="__('Passing percentage')"
					:summary="__('Average of the role-plays and quiz')"
					:modelValue="Boolean(doc.require_passing_score)"
					@update:modelValue="(on: boolean) => set('require_passing_score', on ? 1 : 0)"
				/>
				<SettingRow
					v-if="doc.require_passing_score"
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
							:modelValue="doc.passing_score"
							@change="(e: Event) => set('passing_score', Number((e.target as HTMLInputElement).value))"
						/>
					</template>
				</SettingRow>
				<SettingSwitch
					:label="__('Confirm they understood')"
					:summary="__('They agree to a short statement')"
					:modelValue="Boolean(doc.require_acknowledgement)"
					@update:modelValue="(on: boolean) => set('require_acknowledgement', on ? 1 : 0)"
				/>
				<SettingField
					v-if="doc.require_acknowledgement"
					type="textarea"
					:label="__('What they agree to')"
					:modelValue="doc.acknowledgement_text"
					@change="(e: Event) => set('acknowledgement_text', (e.target as HTMLTextAreaElement).value)"
				/>
				<SettingSwitch
					:label="__('Sign-off in person')"
					:summary="__('Someone checks it with them')"
					:modelValue="Boolean(doc.require_sign_off)"
					@update:modelValue="(on: boolean) => set('require_sign_off', on ? 1 : 0)"
				/>
			</SettingsGroup>
		</template>
	</CourseForm>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import CourseForm from '@/pages/Courses/CourseForm.vue'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingSwitch from '@/components/InlineEdit/SettingSwitch.vue'
import SettingField from '@/components/InlineEdit/SettingField.vue'
import { FormControl } from 'frappe-ui'
import { injectCourseForm } from '@/composables/useRecordForm'
import type { CourseDetails, Resource } from '@/types'

/** Settings of a course built with AI: develop's course settings, then the AI's own. They change
 * the course form's copy, so they save with its Save button like the settings above them. */
defineProps<{ course: Resource<CourseDetails | null> }>()

const form = injectCourseForm()
const doc = computed(
	() => form?.resource.doc as Record<string, any> | null | undefined
)

const set = (field: string, value: unknown) => {
	if (!doc.value) return
	doc.value[field] = value
	form?.markDirty()
}
</script>
