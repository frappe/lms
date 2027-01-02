<template>
	<BooleanSwitch
		v-if="disabled !== undefined"
		variant="row"
		size="sm"
		class="py-3"
		:label="__(field.label)"
		:description="__(field.description ?? '')"
		:model-value="disabled"
		:disabled="saving"
		@update:model-value="save"
	/>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappeGetCall, useFrappePostCall } from '@/data'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import { reportSaveFailure } from '@/composables/useSettingsSource'
import type { SettingsField } from '@/types/settingsSchema'

defineProps<{ field: SettingsField }>()

// Website Settings holds this, and a Moderator may not open that document.
const { data, mutate } = useFrappeGetCall<{ message: boolean }>(
	'lms.lms.doctype.lms_settings.lms_settings.get_disable_signup'
)
const { call } = useFrappePostCall(
	'lms.lms.doctype.lms_settings.lms_settings.set_disable_signup'
)
const disabled = computed(() => data.value?.message)
const saving = ref(false)

const save = (value: boolean) => {
	saving.value = true
	call({ disabled: value })
		.then(() => mutate({ message: value }, { revalidate: false }))
		.then(() => toast.success(__('Saved')))
		.catch(reportSaveFailure)
		.finally(() => (saving.value = false))
}
</script>
