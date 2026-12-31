<template>
	<div>
		<template v-for="(section, index) in sections" :key="index">
			<div
				v-if="index > 0"
				class="mt-2 h-px border-t border-outline-elevation-2"
			/>
			<div
				v-if="section.label"
				class="text-p-base-semibold text-ink-gray-8 mb-1"
				:class="{ 'mt-6': index > 0 }"
			>
				{{ section.label }}
			</div>
			<template
				v-for="(column, columnIndex) in section.columns"
				:key="columnIndex"
			>
				<template
					v-for="(field, fieldIndex) in column.fields"
					:key="`${columnIndex}-${fieldIndex}`"
				>
					<div v-if="field.type == 'Upload'" class="py-3">
						<div class="space-y-1 mb-2">
							<div class="text-p-base-medium text-ink-gray-7">
								{{ __(field.label) }}
							</div>
							<div class="text-p-sm text-ink-gray-6">
								{{ __(field.description) }}
							</div>
						</div>
						<FileUploader
							v-if="!data[field.name]"
							:fileTypes="['image/*']"
							:private="!field.public"
							:validateFile="validateFile"
							@success="(file) => (data[field.name] = file.file_url)"
						>
							<template
								v-slot="{ file, progress, uploading, openFileSelector }"
							>
								<div>
									<Button
										class="text-p-base-medium"
										:loading="uploading"
										@click="openFileSelector"
									>
										{{
											uploading
												? __('Uploading {0}%').format(progress)
												: __('Upload an image')
										}}
									</Button>
								</div>
							</template>
						</FileUploader>
						<div v-else>
							<div class="flex items-center text-sm gap-x-2">
								<div
									class="flex items-center justify-center rounded-4 border border-outline-elevation-2 bg-surface-gray-2"
									:class="field.size == 'lg' ? 'px-5 py-5' : 'px-20 py-8'"
								>
									<img
										:src="safeUrl(fileUrl(data[field.name]))"
										alt=""
										class="rounded-4"
										:class="field.size == 'lg' ? 'w-36' : 'size-6'"
									/>
								</div>
								<div class="flex flex-col flex-wrap">
									<span class="break-all text-ink-gray-9">
										{{ fileName(data[field.name]) }}
									</span>
								</div>
								<button
									type="button"
									:aria-label="__('Remove image')"
									@click="data[field.name] = null"
									class="lucide-x border text-ink-gray-7 border-outline-elevation-2 rounded-5 cursor-pointer w-5 h-5 p-1 ms-4"
								/>
							</div>
						</div>
					</div>

					<div v-else-if="field.type == 'Code'" class="py-3">
						<SettingsCodeField
							v-model="data[field.name]"
							:field="{
								...field,
								mode: 'htmlmixed',
								description:
									'The HTML you add here will be shown on your sign up page.',
							}"
						/>
					</div>

					<div v-else-if="field.type == 'textarea'" class="py-3">
						<div class="text-p-base-medium text-ink-gray-7 mb-2">
							{{ __(field.label) }}
						</div>
						<FormControl
							type="textarea"
							:rows="field.rows || 3"
							v-model="data[field.name]"
							:required="field.reqd"
							:aria-label="__(field.label)"
							:placeholder="field.placeholder || __(field.label)"
						/>
						<div
							v-if="field.description"
							class="text-p-sm text-ink-gray-6 mt-2"
						>
							{{ __(field.description) }}
						</div>
					</div>

					<div v-else class="flex items-center justify-between gap-4 py-3">
						<div class="flex flex-col">
							<div class="text-p-base-medium text-ink-gray-7">
								{{ __(field.label) }}
							</div>
							<div v-if="field.description" class="text-p-sm text-ink-gray-6">
								{{ __(field.description) }}
							</div>
						</div>
						<div class="shrink-0">
							<BooleanSwitch
								v-if="field.type == 'checkbox'"
								size="sm"
								v-model="data[field.name]"
							/>
							<Link
								v-else-if="field.type == 'Link'"
								v-model="data[field.name]"
								:doctype="field.doctype"
								:query="field.query"
								:required="field.reqd"
								:aria-label="__(field.label)"
								class="w-48"
							/>
							<Select
								v-else-if="field.type == 'select'"
								v-model="data[field.name]"
								:options="field.options"
								:aria-label="__(field.label)"
								class="w-48"
							/>
							<component
								:is="controlOf(field)"
								v-else
								:key="field.name"
								:model-value="data[field.name]"
								@update:model-value="(value) => setValue(field, value)"
								v-bind="controlProps(field)"
								:required="field.reqd"
								class="w-48"
								:aria-label="__(field.label)"
								:placeholder="field.placeholder || __(field.label)"
							/>
						</div>
					</div>
				</template>
			</template>
		</template>
	</div>
</template>
<script setup>
import { Button, FileUploader, FormControl, Password, Select } from 'frappe-ui'
import SettingsCodeField from '@/components/Layouts/SettingsCodeField.vue'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import { inject, watch } from 'vue'
import { validateFile } from '@/utils'
import Link from '@/components/Controls/Link.vue'
import { seedCheckboxDefaults } from '@/components/Settings/mobileSettings'
import { safeUrl } from '@/utils/safeUrl'

// The FileUploader above binds :private="!field.public", and it
// is written inline deliberately. Privacy is the FIELD's decision, never this
// component's: the backend maps every Attach / Attach Image field of a
// third-party <Gateway> Settings doctype to type 'Upload' (api.py
// get_transformed_fields), and those reach here via PaymentGatewayDetails —
// merchant QR codes and KYC documents among them. Only a field that opts in with
// `public: true` may be world-readable; everything else keeps frappe's private
// default. Behind a helper the privacy ratchet in publicImageUploads.test.ts can
// only see "computed" and would stop catching a flip to public.

// Every `password` field is a secret, so all of them get Password's masked box
// and reveal toggle rather than a bare type="password". Password takes no `type`
// prop: handing it one would land on the input and override its own show/hide.
const controlOf = (field) =>
	field.type === 'password' ? Password : FormControl

const user = inject('$user', null)

const controlProps = (field) =>
	field.type === 'password'
		? {}
		: {
				type: field.type,
				rows: field.rows,
				options: field.options,
				min: field.min,
				disabled: field.systemManagerOnly && !user?.data?.is_system_manager,
		  }

// A stored secret loads as asterisks: what is typed after them is the new one,
// and asterisks alone are no secret.
const setValue = (field, value) => {
	if (field.type === 'password' && typeof value === 'string') {
		if (/^\*+$/.test(value)) return
		value = value.replace(/^\*+/, '')
	}
	props.data[field.name] = value
}

const props = defineProps({
	sections: {
		type: Array,
		required: true,
	},
	data: {
		type: Object,
		required: true,
	},
})

// Attach fields arrive from the backend as a {file_name, file_url} object, but
// become a plain file_url string after a fresh upload. Handle both shapes.
const fileUrl = (value) =>
	value && typeof value === 'object' ? value.file_url : value

const fileName = (value) => {
	const url = fileUrl(value)
	return value && typeof value === 'object' && value.file_name
		? value.file_name
		: (url || '').split('/').pop()
}

watch(
	() => props.data,
	(data) => {
		if (data) seedCheckboxDefaults(props.sections, data)
	},
	{ immediate: true }
)
</script>
