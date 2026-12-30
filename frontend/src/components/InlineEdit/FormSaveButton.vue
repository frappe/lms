<template>
	<div class="inline-flex items-center gap-2">
		<!-- A draft is unsaved by nature; its Draft badge already says so. -->
		<Badge v-if="form.isDirty.value && !form.hasEdits" theme="amber">
			{{ __('Not saved') }}
		</Badge>
		<span
			class="inline-flex"
			@mouseenter="form.previewRequired(true)"
			@mouseleave="form.previewRequired(false)"
			@focusin="form.previewRequired(true)"
			@focusout="form.previewRequired(false)"
		>
			<ShortcutTooltip v-if="canSave" :label="__('Save')">
				<Button
					variant="solid"
					:loading="form.isSaving.value"
					@click="form.submit()"
				>
					{{ __('Save') }}
				</Button>
			</ShortcutTooltip>
			<Tooltip v-else :text="tooltip" :hoverDelay="100">
				<Button
					:variant="form.isDirty.value ? 'solid' : 'subtle'"
					:disabled="!form.isDirty.value"
					@click="form.submit()"
				>
					{{ __('Save') }}
				</Button>
			</Tooltip>
		</span>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Badge, Button, Tooltip } from 'frappe-ui'
import ShortcutTooltip from '@/components/ShortcutTooltip.vue'
import type { RecordForm } from '@/composables/useRecordForm'
import { joinLabels } from '@/utils/courseForm'

/** Save for a course or batch form. Hovering rings every empty required field. */
const props = defineProps<{ form: RecordForm }>()

const canSave = computed(
	() => props.form.isDirty.value && !props.form.missingFields.value.length
)

const tooltip = computed<string>(() => {
	const missing = props.form.missingFields.value
	if (!missing.length) return __('No changes to save')
	return __('Add {0} to save').format(joinLabels(missing.map((f) => f.label)))
})
</script>
