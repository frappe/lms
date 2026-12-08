<template>
	<div
		class="flex flex-col gap-3 rounded-7 border border-outline-gray-2 p-4"
		:class="enabled ? 'bg-surface-base' : 'bg-surface-gray-1'"
	>
		<div class="flex items-start gap-3">
			<div
				class="flex size-9 shrink-0 items-center justify-center rounded-5 border border-outline-gray-2 bg-surface-base"
			>
				<span :class="[icon, 'size-4 text-ink-gray-7']" aria-hidden="true" />
			</div>
			<div
				class="min-w-0 flex-1 truncate pt-2 text-p-base-medium text-ink-gray-8"
			>
				{{ title }}
			</div>
			<Switch
				:model-value="Boolean(enabled)"
				:disabled="disabled"
				:aria-label="__('Enable {0}').format(title)"
				@update:model-value="(value: boolean) => emit('toggle', value)"
			/>
		</div>
		<div v-if="pattern" class="truncate font-mono text-p-sm text-ink-gray-6">
			{{ pattern }}
		</div>
		<div class="mt-auto flex min-h-7 items-center justify-between gap-2">
			<span class="text-p-sm text-ink-gray-6">{{ usage }}</span>
			<Button
				v-if="configurable"
				data-testid="embed-configure"
				:label="__('Configure')"
				:disabled="disabled"
				@click="emit('configure')"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, Switch } from 'frappe-ui'

const props = defineProps<{
	title: string
	icon: string
	enabled: boolean | 0 | 1
	lessons?: number
	pattern?: string
	configurable?: boolean
	disabled?: boolean
}>()

const emit = defineEmits<{ toggle: [value: boolean]; configure: [] }>()

const usage = computed(() => {
	if (!props.enabled) return __('Off')
	if (!props.lessons) return __('Not used yet')
	if (props.lessons === 1) return __('In 1 lesson')
	return __('In {0} lessons').format(props.lessons)
})
</script>
