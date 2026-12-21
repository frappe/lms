<template>
	<div>
		<p v-if="moment.prompt" class="mb-3 text-p-sm text-ink-gray-7">
			{{ moment.prompt }}
		</p>
		<!-- The sentence reads as one line of prose; each blank is a tappable chip inside it. -->
		<p class="text-p-base leading-8 text-ink-gray-9">
			<template v-for="(part, i) in parts" :key="i">
				<span>{{ part }}</span>
				<button
					v-if="i < blanks"
					type="button"
					:disabled="!!result || !filled[i]"
					class="mx-1 inline-flex min-w-16 items-center justify-center rounded-4 border px-2 py-0.5 align-baseline text-p-sm transition-colors"
					:class="blankClass(i)"
					:aria-label="
						filled[i]
							? __('Blank {0}: {1}. Tap to clear').format(i + 1, filled[i])
							: __('Blank {0}, empty').format(i + 1)
					"
					@click="filled[i] = null"
				>
					{{ filled[i] || ' ' }}
				</button>
			</template>
		</p>
		<div v-if="!result" class="mt-3 flex flex-wrap gap-2">
			<Button
				v-for="(piece, i) in pieces"
				:key="i"
				size="sm"
				class="h-auto min-h-7 max-w-full py-1 [&>span]:whitespace-normal [&>span]:text-start"
				:disabled="used(i)"
				@click="place(piece)"
			>
				{{ piece }}
			</Button>
		</div>
		<!-- After the check the words stay in view: the tutor may ask which of them fits. -->
		<ul
			v-else
			class="mt-3 flex flex-wrap gap-2"
			:aria-label="__('The words you could pick')"
			data-testid="fill-pieces"
		>
			<li
				v-for="(piece, i) in pieces"
				:key="i"
				class="rounded-4 border border-outline-gray-2 px-2 py-1 text-p-sm"
				:class="used(i) ? 'text-ink-gray-6' : 'text-ink-gray-9'"
			>
				{{ piece }}
			</li>
		</ul>
		<div v-if="!result" class="mt-3 flex items-center justify-between gap-3">
			<span class="text-p-xs text-ink-gray-6">{{
				blanks === 1
					? __('Tap a piece, tap another to change')
					: __('Tap a piece, tap a blank to change')
			}}</span>
			<Button
				variant="solid"
				size="sm"
				:disabled="!blanks || filled.some((piece) => !piece)"
				:label="__('Check')"
				@click="check"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button } from 'frappe-ui'

const props = defineProps<{
	moment: Record<string, any>
	result?: Record<string, any> | null
}>()
const emit = defineEmits<{ answer: [result: Record<string, unknown>] }>()

const parts: string[] = String(props.moment.text || '').split(/_{3,}/)
const answers: string[] = (props.moment.answers || []).slice(
	0,
	parts.length - 1
)
// A blank the model forgot an answer for is not shown, so the sentence still checks.
const blanks = answers.length
// One piece per blank, so an answer two blanks share is offered twice; a distractor only once.
const extras = (props.moment.extra_pieces || []).filter(
	(piece: string, i: number, all: string[]) =>
		piece && !answers.includes(piece) && all.indexOf(piece) === i
)
const pieces = [...answers.filter(Boolean), ...extras].sort(
	() => Math.random() - 0.5
)
// A piece is used up once the blanks hold as many of its text as come up to it in the tray.
const used = (i: number) => {
	const text = pieces[i]
	const upTo = pieces.slice(0, i + 1).filter((p) => p === text).length
	return filled.value.filter((p) => p === text).length >= upTo
}
const filled = ref<(string | null)[]>(
	props.result?.filled || answers.map(() => null)
)

// With one blank, a new piece replaces the one in it: people expect tapping another option
// to change their answer. With more, a new piece only fills an empty blank, and tapping a
// filled blank clears it, so the piece they meant to change is the one that goes.
const place = (piece: string) => {
	const empty = filled.value.indexOf(null)
	if (empty !== -1) filled.value[empty] = piece
	else if (blanks === 1) filled.value[0] = piece
}

const rows = () =>
	answers.map((right, i) => ({
		blank: i + 1,
		theirs: filled.value[i],
		right,
	}))
const wrongBlanks = computed(() =>
	rows().filter((row) => row.theirs !== row.right)
)

const check = () => {
	if (props.result || !blanks || filled.value.some((piece) => !piece)) return
	const wrong = wrongBlanks.value
	emit('answer', {
		correct: !wrong.length,
		filled: filled.value,
		summary: { wrong },
	})
}

const blankClass = (i: number) => {
	if (!props.result)
		return filled.value[i]
			? 'border-outline-gray-3 bg-surface-gray-1 font-medium'
			: 'border-dashed border-outline-gray-4 bg-surface-base'
	return filled.value[i] === answers[i]
		? 'border-outline-green-2 bg-surface-green-1 font-medium'
		: 'border-outline-amber-2 bg-surface-amber-1 font-medium'
}
</script>
