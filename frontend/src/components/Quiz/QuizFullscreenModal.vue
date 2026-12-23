<template>
	<Teleport :to="target">
		<div
			v-if="locked"
			data-testid="fullscreen-warning-modal"
			class="fixed inset-0 z-[100] flex items-center justify-center bg-black-overlay-700 backdrop-blur-sm p-4 text-center"
			role="dialog"
			aria-modal="true"
			aria-labelledby="quiz-fullscreen-title"
		>
			<div
				class="w-full max-w-md rounded-7 border border-outline-gray-2 bg-surface-base p-6 text-ink-gray-9 shadow-2xl"
			>
				<div
					class="mx-auto mb-4 flex size-12 items-center justify-center rounded-full bg-surface-red-2 text-ink-red-5"
				>
					<span class="lucide-maximize size-6" />
				</div>
				<h3
					id="quiz-fullscreen-title"
					class="text-lg font-semibold text-ink-gray-9"
				>
					{{ __('Full-screen mode required') }}
				</h3>
				<p class="mt-2 text-sm text-ink-gray-6">
					{{
						isProctored
							? __(
									'This exam has to stay in full-screen. Return to full screen to continue.'
							  )
							: __(
									'This quiz requires full-screen mode. Return to full screen to continue.'
							  )
					}}
				</p>
				<div class="mt-6 flex flex-col gap-2.5">
					<Button
						ref="returnButton"
						variant="solid"
						theme="red"
						size="md"
						class="w-full justify-center"
						@click="emit('return')"
					>
						{{ __('Return to full screen') }}
					</Button>
					<Button
						variant="subtle"
						size="md"
						class="w-full justify-center"
						@click="emit('leave')"
					>
						{{ __('Submit and leave') }}
					</Button>
				</div>
			</div>
		</div>
	</Teleport>
</template>

<script setup lang="ts">
import { ref, nextTick, watch } from 'vue'
import type { TeleportProps } from 'vue'
import { Button } from 'frappe-ui'

const props = defineProps<{
	target: TeleportProps['to']
	locked: boolean
	isProctored: boolean
}>()

const emit = defineEmits<{ return: []; leave: [] }>()

const returnButton = ref<{ $el?: HTMLElement } | HTMLElement | null>(null)

// The modal takes focus when it opens, so a keyboard user lands on the way back.
watch(
	() => props.locked,
	async (locked) => {
		if (!locked) return
		await nextTick()
		const target = returnButton.value
		const el = target && '$el' in target ? target.$el : target
		;(el as HTMLElement | undefined)?.focus?.()
	}
)
</script>
