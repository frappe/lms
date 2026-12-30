<template>
	<!-- Bleeds as far as a switch row does, so the lines between mixed rows are one length. -->
	<div class="setting-row -mx-2 px-2 py-3.5">
		<!-- The control drops below the label when both don't fit on one line. -->
		<div class="flex flex-wrap items-center gap-x-6 gap-y-2">
			<div class="min-w-0 grow basis-48">
				<div
					class="text-base-medium"
					:class="danger ? 'text-ink-red-6' : 'text-ink-gray-9'"
				>
					{{ label }}
				</div>
				<div v-if="summary" class="mt-0.5 text-p-sm text-ink-gray-6">
					{{ summary }}
				</div>
			</div>
			<div
				v-if="$slots.control || removeLabel"
				class="relative ms-auto flex min-w-0 max-w-full shrink-0 items-center justify-end gap-1"
			>
				<slot name="control" />
				<Button
					v-if="removeLabel"
					variant="ghost"
					class="row-remove"
					:aria-label="removeLabel"
					@click="emit('remove')"
				>
					<template #icon>
						<span class="lucide-x size-4" aria-hidden="true" />
					</template>
				</Button>
			</div>
		</div>
		<div v-if="$slots.default" class="mt-3">
			<slot />
		</div>
	</div>
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'

/** One row in a settings box: label, one-line summary, control on the end.
 * With `removeLabel`, a remove button follows the control, shown on hover or focus. */
defineProps<{
	label: string
	summary?: string
	danger?: boolean
	removeLabel?: string
}>()

const emit = defineEmits<{ remove: [] }>()
</script>
