<template>
	<label
		class="relative flex w-full min-w-0 flex-col gap-2.5 rounded-7 border px-4 py-3.5 focus-within:ring-2 focus-within:ring-[color:var(--outline-gray-3)]"
		:class="rowClass"
	>
		<span class="flex min-w-0 items-center gap-3.5">
			<slot name="control" />
			<span
				v-if="letter"
				aria-hidden="true"
				class="flex size-[26px] shrink-0 items-center justify-center rounded-6 text-sm font-semibold"
				:class="keyClass"
			>
				{{ letter }}
			</span>
			<span
				class="min-w-0 flex-1 break-words text-p-base [&_img]:h-auto [&_img]:max-w-full"
				:class="state === 'faded' ? 'text-ink-gray-6' : 'text-ink-gray-9'"
			>
				<slot />
			</span>
			<span
				v-if="tag"
				aria-hidden="true"
				class="shrink-0 text-sm font-medium"
				:class="state === 'wrong' ? 'text-ink-red-6' : 'text-ink-green-7'"
			>
				{{ tag }}
			</span>
			<slot name="end" />
		</span>
		<span
			v-if="$slots.explanation"
			class="ms-10 break-words text-p-sm text-ink-gray-8"
		>
			<slot name="explanation" />
		</span>
	</label>
</template>

<script setup lang="ts">
import { computed } from 'vue'

/**
 * One answer of a question. Before Check it is idle or selected; after, the right answer
 * and a wrong pick are marked, and the rest fade.
 */
const props = defineProps<{
	letter?: string
	state?: 'idle' | 'selected' | 'right' | 'wrong' | 'faded'
	tag?: string
}>()

const rowClass = computed(() => {
	switch (props.state) {
		case 'selected':
			return 'cursor-pointer border-[color:var(--ink-gray-9)] shadow-[inset_0_0_0_1px_var(--ink-gray-9)]'
		case 'right':
			return 'border-outline-green-2 bg-surface-green-1'
		case 'wrong':
			return 'border-outline-red-3 bg-surface-red-1'
		case 'faded':
			return 'border-outline-gray-1'
		default:
			return 'cursor-pointer border-outline-gray-2 hover:bg-surface-gray-1'
	}
})

// The chosen key fills only while answering; after Check the row says which is which.
const keyClass = computed(() =>
	props.state === 'selected'
		? 'bg-surface-gray-7 text-ink-gray-1'
		: props.state === 'faded'
		? 'bg-surface-gray-2 text-ink-gray-6'
		: 'bg-surface-gray-2 text-ink-gray-7'
)
</script>
