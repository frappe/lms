<template>
	<div>
		<Dialog
			v-model:open="fullscreenLeaveOpen"
			:title="__('Submit and leave quiz?')"
			:actions="[
				{
					size: 'sm',
					label: __('Submit and leave'),
					variant: 'solid',
					theme: 'red',
					onClick() {
						emit('submitAndLeave')
					},
				},
			]"
		>
			<template #default>
				<p class="text-base text-ink-gray-6 leading-5">
					{{
						__(
							'Your current answers will be submitted and this attempt will end. You cannot undo this.'
						)
					}}
				</p>
			</template>
		</Dialog>
		<Dialog
			v-model:open="submitOpen"
			:title="__('Are you sure you want to submit the quiz?')"
			:actions="[
				{
					size: 'sm',
					label: __('Submit'),
					variant: 'solid',
					onClick() {
						emit('submit')
						submitOpen = false
					},
				},
			]"
		>
			<template #default>
				<div class="space-y-3">
					<p v-if="unattempted > 0" class="text-base text-ink-gray-6 leading-5">
						{{
							__(
								'You have {0} unattempted {1}. They will be marked incorrect if you submit.'
							).format(
								unattempted,
								unattempted == 1 ? __('question') : __('questions')
							)
						}}
					</p>
					<p v-else class="text-base text-ink-gray-6 leading-5">
						{{ __('All questions have been attempted.') }}
					</p>
					<div class="space-y-1.5">
						<div
							class="flex h-2.5 rounded-full overflow-hidden bg-surface-gray-3"
						>
							<div
								class="h-full rounded-full transition-all"
								:class="
									attemptedCount === questionCount
										? 'bg-surface-green-7'
										: 'bg-surface-green-7'
								"
								:style="{
									width: (attemptedCount / questionCount) * 100 + '%',
								}"
							/>
						</div>
						<div class="flex justify-between text-xs">
							<span class="text-ink-green-6 font-medium">{{
								__('{0} attempted').format(attemptedCount)
							}}</span>
							<span
								:class="
									unattempted > 0
										? 'text-ink-orange-6 font-medium'
										: 'text-ink-gray-6'
								"
							>
								{{ __('{0} unattempted').format(unattempted) }}
							</span>
						</div>
					</div>
				</div>
			</template>
		</Dialog>
		<Dialog
			v-model:open="leaveOpen"
			:title="__('Leave the quiz?')"
			:actions="[
				{
					size: 'sm',
					label: __('Leave and submit'),
					variant: 'solid',
					theme: 'red',
					onClick() {
						emit('answerLeave', true)
					},
				},
				{
					size: 'sm',
					label: __('Stay'),
					onClick() {
						emit('answerLeave', false)
					},
				},
			]"
		>
			<template #default>
				<p class="text-base leading-5 text-ink-gray-6">
					{{
						__(
							'This is a proctored quiz. Leaving this page submits it now with the answers you have given so far.'
						)
					}}
				</p>
			</template>
		</Dialog>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Dialog } from 'frappe-ui'

const props = defineProps<{ questionCount: number; attemptedCount: number }>()

const submitOpen = defineModel<boolean>('submitOpen', { required: true })
const fullscreenLeaveOpen = defineModel<boolean>('fullscreenLeaveOpen', {
	required: true,
})
const leaveOpen = defineModel<boolean>('leaveOpen', { required: true })

const emit = defineEmits<{
	submit: []
	submitAndLeave: []
	answerLeave: [leave: boolean]
}>()

const unattempted = computed(() => props.questionCount - props.attemptedCount)
</script>
