<template>
	<div>
		<p class="mb-3 text-p-base text-ink-gray-9">{{ moment.question }}</p>
		<div class="space-y-1.5" role="radiogroup" :aria-label="moment.question">
			<button
				v-for="i in order"
				:key="i"
				type="button"
				role="radio"
				:aria-checked="picked === i"
				:disabled="!!result"
				class="flex w-full items-center gap-2.5 rounded-5 border px-3 py-2 text-start text-p-sm transition-colors"
				:class="optionClass(i)"
				@click="picked = i"
			>
				<span class="size-4 shrink-0" :class="optionIcon(i)" />
				<span class="text-ink-gray-8">{{ optionText(moment.options[i]) }}</span>
			</button>
		</div>
		<div v-if="!result" class="mt-3 flex justify-end">
			<Button
				variant="solid"
				size="sm"
				:label="__('Check')"
				:disabled="picked === null"
				@click="check"
			/>
		</div>
		<p v-else class="mt-3 text-p-sm text-ink-gray-7">{{ verdict }}</p>
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button } from 'frappe-ui'
import { seededOrder } from '@/utils/shuffle'

const props = defineProps<{
	moment: Record<string, any>
	result?: Record<string, any> | null
}>()
const emit = defineEmits<{ answer: [result: Record<string, unknown>] }>()

// Lumi no longer sets this kind: it asked how sure the learner was, one step more than any
// other exercise. One already in a lesson is answered like the rest, by picking and checking.
const picked = ref<number | null>(props.result?.picked ?? null)

// The model occasionally drifts off schema and sends options as bare strings;
// showing the text still beats six blank rows.
const optionText = (option: unknown): string =>
	typeof option === 'string'
		? option
		: (option as { text?: string })?.text || ''

// Options show in a shuffled order; `picked` stays the option's own index.
const order = computed(() =>
	seededOrder(
		(props.moment.options || []).length,
		props.moment.question +
			(props.moment.options || []).map(optionText).join('|')
	)
)

const correctIndex = computed(() =>
	(props.moment.options || []).findIndex(
		(o: { correct?: boolean }) => o?.correct
	)
)

const verdict = computed(() => {
	if (!props.result) return ''
	return props.result.correct
		? __('Right.')
		: __('Not this time. Your tutor will clear it up.')
})

const check = () => {
	const correct = picked.value === correctIndex.value
	emit('answer', {
		correct,
		picked: picked.value,
		summary: {
			their_answer: optionText(props.moment.options[picked.value as number]),
			right_answer: optionText(props.moment.options[correctIndex.value]),
		},
	})
}

const optionClass = (i: number) => {
	if (!props.result)
		return picked.value === i
			? 'border-outline-gray-4 bg-surface-gray-2'
			: 'border-outline-gray-1 bg-surface-base hover:border-outline-gray-3'
	if (i === picked.value)
		return i === correctIndex.value
			? 'border-outline-green-2 bg-surface-green-1'
			: 'border-outline-amber-2 bg-surface-amber-1'
	return 'border-outline-gray-1 bg-surface-base opacity-60'
}

const optionIcon = (i: number) => {
	if (!props.result)
		return picked.value === i
			? 'lucide-circle-dot text-ink-gray-8'
			: 'lucide-circle text-ink-gray-6'
	if (i === picked.value)
		return i === correctIndex.value
			? 'lucide-circle-check text-ink-green-6'
			: 'lucide-circle-x text-ink-amber-6'
	return 'lucide-circle text-ink-gray-6'
}
</script>
