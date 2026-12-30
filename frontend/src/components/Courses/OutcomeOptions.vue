<template>
	<!-- The lines between rows sit on plain wrappers: on the rounded hover box they curved. -->
	<div class="divide-y divide-outline-gray-1">
		<div v-for="option in options" :key="option.label">
			<button
				type="button"
				class="-mx-3 flex w-[calc(100%+1.5rem)] items-center gap-4 rounded-7 px-3 py-3.5 text-start hover:bg-surface-gray-2"
				@click="emit('pick', option.outcome)"
			>
				<span class="min-w-0 flex-1">
					<span class="block truncate text-p-base text-ink-gray-9">{{
						option.label
					}}</span>
					<span
						class="mt-1 text-p-sm text-ink-gray-6"
						:class="wrap ? 'line-clamp-2' : 'block truncate'"
						:title="option.outcome"
						>{{ option.outcome }}</span
					>
				</span>
				<span
					class="lucide-arrow-right size-4 shrink-0 text-ink-gray-5 rtl:rotate-180"
					aria-hidden="true"
				/>
			</button>
		</div>
		<div v-if="$slots.default">
			<slot />
		</div>
	</div>
</template>

<script setup lang="ts">
import type { OutcomeOption } from '@/composables/useOutcomeSuggestions'

/**
 * The goals Lumi drafted from the material, one row each; picking one fills the goal. `wrap`
 * gives each goal two lines, for a narrow column: picked, it shows whole in the goal box.
 */
defineProps<{ options: OutcomeOption[]; wrap?: boolean }>()
const emit = defineEmits<{ pick: [outcome: string] }>()
</script>
