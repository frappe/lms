<template>
	<div
		v-if="!showsAnswers"
		class="rounded-6 border border-outline-gray-2 p-3.5"
	>
		<div class="text-sm-semibold text-ink-gray-9">
			{{ __('Questions') }}
		</div>
		<nav
			:aria-label="__('Question navigation')"
			class="mt-2 flex flex-wrap items-center gap-2"
		>
			<button
				v-for="index in total"
				:key="index"
				type="button"
				:aria-label="
					(attempted.includes(index)
						? __('Question {0}, answered')
						: __('Question {0}, not answered')
					).format(index)
				"
				:aria-current="active == index ? 'step' : undefined"
				@click="emit('goTo', index)"
				class="relative flex h-6 w-6 cursor-pointer items-center justify-center rounded-full text-sm"
				:class="{
					'bg-surface-gray-7 text-ink-base font-medium': active == index,
					'bg-surface-blue-2 text-ink-blue-5':
						active != index && attempted.includes(index),
					'bg-surface-gray-3': active != index && !attempted.includes(index),
				}"
			>
				{{ index }}
				<CircleCheck
					v-if="attempted.includes(index)"
					class="absolute -top-1.5 -end-1.5 size-4 stroke-1.5 shrink-0 rounded-full bg-surface-base text-ink-green-8 fill-none"
					aria-hidden="true"
				/>
			</button>
		</nav>
	</div>

	<div
		v-if="reviewed.length"
		class="rounded-6 border border-outline-gray-2 p-3.5"
	>
		<div class="text-sm-semibold text-ink-gray-9">
			{{ __('Questions marked for review') }}
		</div>
		<div class="mt-2 flex flex-wrap items-center gap-2">
			<button
				v-for="index in reviewed"
				:key="index"
				type="button"
				@click="emit('goTo', index)"
				class="flex h-6 w-6 cursor-pointer items-center justify-center rounded-full bg-surface-gray-3 text-sm"
			>
				{{ index }}
			</button>
		</div>
	</div>
</template>

<script setup lang="ts">
import { CircleCheck } from 'lucide-vue-next'

defineProps<{
	total: number
	active: number
	attempted: number[]
	reviewed: number[]
	showsAnswers: boolean
}>()

const emit = defineEmits<{ goTo: [question: number] }>()
</script>
