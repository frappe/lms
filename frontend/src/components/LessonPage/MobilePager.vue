<template>
	<div class="flex items-center gap-2 border-b bg-surface-base px-5 py-2.5">
		<Button
			variant="subtle"
			class="!size-9"
			:label="__('Previous lesson')"
			:disabled="!hasPrev"
			@click="emit('prev')"
		>
			<template #icon>
				<span class="lucide-chevron-left size-4 rtl:rotate-180" />
			</template>
		</Button>
		<!-- An AI lesson fills the screen, so its chapters open from here, not a floating button. -->
		<button
			v-if="isAILesson"
			type="button"
			class="mx-auto flex min-w-0 items-center gap-1.5 rounded-5 px-2 py-1 text-p-xs font-medium tabular-nums text-ink-gray-6 hover:bg-surface-gray-2"
			:aria-label="
				__('Chapters, lesson {0} of {1}').format(lessonIndex, lessonTotal)
			"
			@click="emit('chapters')"
		>
			<span class="lucide-layers size-3.5" aria-hidden="true" />
			{{ lessonIndex }} / {{ lessonTotal }}
			<span
				v-if="endStepDue"
				class="size-2 rounded-full bg-surface-amber-7"
				aria-hidden="true"
			/>
		</button>
		<div
			v-else
			class="min-w-0 flex-1 text-center text-p-xs font-medium tabular-nums text-ink-gray-6"
		>
			{{ lessonIndex }} / {{ lessonTotal }}
		</div>
		<Button
			variant="subtle"
			class="!size-9"
			:label="
				isNextLocked
					? __('Complete this lesson to move to the next')
					: __('Next lesson')
			"
			:disabled="!canGoNext"
			@click="emit('next')"
		>
			<template #icon>
				<span v-if="isNextLocked" class="lucide-lock size-4" />
				<span v-else class="lucide-chevron-right size-4 rtl:rotate-180" />
			</template>
		</Button>
	</div>
</template>
<script setup lang="ts">
import { Button } from 'frappe-ui'

defineProps<{
	lessonIndex: number
	lessonTotal: number
	hasPrev: boolean
	canGoNext: boolean
	isNextLocked: boolean
	isAILesson: boolean
	endStepDue: boolean
}>()
const emit = defineEmits<{ (e: 'prev' | 'next' | 'chapters'): void }>()
</script>
