<template>
	<section v-if="editable || modelValue" class="space-y-3">
		<h2 :id="headingId" class="text-3xl-semibold text-ink-gray-9">
			{{ title }}
		</h2>
		<RichTextField
			v-if="editable"
			bleed
			:modelValue="modelValue"
			:ariaLabelledby="headingId"
			:placeholder="placeholder"
			:missing="missing"
			@update:modelValue="(value) => emit('update:modelValue', value)"
		/>
		<div
			v-else
			v-safe-html:rich="modelValue"
			class="ProseMirror prose prose-sm max-w-none !whitespace-normal prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2"
		/>
	</section>
</template>

<script setup lang="ts">
import { useId } from 'vue'
import RichTextField from '@/components/InlineEdit/RichTextField.vue'

/** A course or batch description: a rich text field while editing, else the rendered text. */
defineProps<{
	title: string
	modelValue?: string | null
	editable?: boolean
	placeholder?: string
	missing?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const headingId = useId()
</script>
