<template>
	<div>
		<ol :aria-label="__('Key ideas')">
			<li
				v-for="(point, i) in points"
				:key="i"
				class="border-b border-outline-gray-1 last:border-b-0"
			>
				<div class="flex items-center gap-3 py-1.5">
					<span class="w-4 shrink-0 text-p-base tabular-nums text-ink-gray-6">
						{{ i + 1 }}
					</span>
					<input
						v-model="point.heading"
						class="-ms-2 min-w-0 flex-1 rounded-5 border-0 bg-transparent px-2 py-1 text-p-base font-medium text-ink-gray-9 placeholder:font-normal placeholder:text-ink-gray-5 hover:bg-surface-gray-1 focus:bg-surface-gray-1 focus:ring-0"
						:placeholder="__('New key idea')"
						:aria-label="__('Key idea {0}').format(i + 1)"
					/>
					<Tooltip :text="__('Remove key idea')">
						<Button
							variant="ghost"
							:aria-label="__('Remove key idea {0}').format(i + 1)"
							:disabled="points.length <= MIN_KEY_IDEAS"
							@click="remove(i)"
						>
							<template #icon>
								<span class="lucide-trash-2 size-4 text-ink-red-5" />
							</template>
						</Button>
					</Tooltip>
					<Button
						variant="ghost"
						:aria-label="
							open.has(i)
								? __('Hide notes for key idea {0}').format(i + 1)
								: __('Show notes for key idea {0}').format(i + 1)
						"
						:aria-expanded="open.has(i)"
						@click="toggle(i)"
					>
						<template #icon>
							<span
								class="lucide-chevron-down size-4 text-ink-gray-6 transition-transform"
								:class="{ 'rotate-180': open.has(i) }"
							/>
						</template>
					</Button>
				</div>
				<div v-if="open.has(i)" class="pb-3 ps-7">
					<FormControl
						v-model="point.body"
						type="textarea"
						variant="outline"
						class="!resize-none"
						:rows="6"
						:aria-label="__('Notes for key idea {0}').format(i + 1)"
						:placeholder="__('What Lumi teaches about this idea')"
					/>
				</div>
			</li>
		</ol>

		<div class="mt-3 flex flex-wrap items-center gap-2">
			<Button
				variant="subtle"
				:label="__('Add key idea')"
				:disabled="full || suggesting"
				@click="add([{ heading: '', body: '', source: '' }])"
			>
				<template #prefix>
					<span class="lucide-plus size-4 text-ink-gray-7" />
				</template>
			</Button>
			<Button
				variant="subtle"
				:label="suggesting ? __('Suggesting') : __('Suggest more')"
				:loading="suggesting"
				:disabled="full"
				@click="suggestMore"
			>
				<template #prefix>
					<span class="lucide-sparkles size-4 text-ink-gray-7" />
				</template>
			</Button>
			<span v-if="full" class="text-p-sm text-ink-gray-6">
				{{ __('A lesson holds at most 12') }}
			</span>
		</div>
		<p v-if="tooFew" class="mt-2 text-p-sm text-ink-gray-6">
			{{ __('A lesson needs at least 3 key ideas.') }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { Button, call, FormControl, toast, Tooltip } from 'frappe-ui'
import { resourceErrorMessage } from '@/utils/resource'

export interface KeyIdea {
	heading: string
	body: string
	source?: string
}

/**
 * A lesson with Lumi's key ideas, changed where they are listed: each idea's title in its row,
 * and its notes, what Lumi teaches from, under it when opened. Closed, the list fits without
 * scrolling.
 */
const props = defineProps<{ lesson: string }>()
const points = defineModel<KeyIdea[]>('points', { required: true })

// What the server holds a lesson with Lumi to.
const MIN_KEY_IDEAS = 3
const MAX_KEY_IDEAS = 12

const full = computed(() => points.value.length >= MAX_KEY_IDEAS)
const tooFew = computed(
	() =>
		points.value.filter((point) => point.heading.trim()).length < MIN_KEY_IDEAS
)

const open = ref(new Set<number>())
const toggle = (i: number) => {
	const next = new Set(open.value)
	if (!next.delete(i)) next.add(i)
	open.value = next
}

/** New key ideas go at the end, and the first of them opens. */
const add = (ideas: KeyIdea[]) => {
	const room = MAX_KEY_IDEAS - points.value.length
	if (!ideas.length || room <= 0) return
	const first = points.value.length
	points.value.push(...ideas.slice(0, room))
	open.value = new Set([...open.value, first])
}

/** The open notes below a removed idea move up with their ideas. */
const remove = (i: number) => {
	points.value.splice(i, 1)
	open.value = new Set(
		[...open.value].filter((n) => n !== i).map((n) => (n > i ? n - 1 : n))
	)
}

// Lumi drafts key ideas the lesson does not have yet, from the course's material; they arrive as
// ordinary key ideas, saved with the lesson like any other edit.
const suggesting = ref(false)
let gone = false
onBeforeUnmount(() => (gone = true))

const suggestMore = async () => {
	if (suggesting.value) return
	suggesting.value = true
	try {
		const session = await call('lms.lms.ai.api.suggest_key_ideas', {
			lesson: props.lesson,
			points: points.value.map(({ heading, body }) => ({ heading, body })),
		})
		let state = { running: true, ideas: [] as KeyIdea[], error: '' }
		while (state.running && !gone) {
			await new Promise((resolve) => setTimeout(resolve, 1500))
			state = await call('lms.lms.ai.api.key_ideas_state', { session })
		}
		if (gone) return
		if (state.error) toast.error(state.error)
		add(state.ideas || [])
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		suggesting.value = false
	}
}
</script>
