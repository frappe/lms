<template>
	<div>
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div>
				<h3 class="text-base font-semibold text-ink-gray-9">
					{{ __('Key ideas') }}
				</h3>
				<p class="mt-0.5 text-p-sm text-ink-gray-6">
					{{
						full
							? __('A lesson holds at most 12')
							: __('What Lumi checks before practice')
					}}
				</p>
			</div>
			<div class="flex gap-2">
				<Button
					variant="subtle"
					:label="suggesting ? __('Suggesting') : __('Suggest more')"
					:loading="suggesting"
					:disabled="full"
					@click="suggestMore"
				>
					<template #prefix
						><span class="lucide-sparkles size-4 text-ink-gray-7"
					/></template>
				</Button>
				<Button
					variant="subtle"
					:label="__('Add')"
					:disabled="full || suggesting"
					@click="add([{ heading: '', body: '', source: '' }])"
				>
					<template #prefix
						><span class="lucide-plus size-4 text-ink-gray-7"
					/></template>
				</Button>
			</div>
		</div>

		<div class="mt-3 flex gap-5">
			<!-- On a phone only one side fits: the list, then the open key idea. -->
			<ol
				class="w-full shrink-0 sm:block sm:w-72"
				:class="{ hidden: editingOnPhone }"
				:aria-label="__('Key ideas')"
			>
				<li v-for="(point, i) in points" :key="i">
					<button
						type="button"
						class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-start"
						:class="
							i === open ? 'bg-surface-gray-3' : 'hover:bg-surface-gray-2'
						"
						:aria-current="i === open"
						@click="show(i)"
					>
						<span class="w-4 shrink-0 text-end text-p-sm text-ink-gray-6">
							{{ i + 1 }}
						</span>
						<span
							class="min-w-0 flex-1 truncate text-base"
							:class="[
								{ 'font-medium': i === open },
								!point.heading.trim()
									? 'text-ink-gray-6'
									: i === open
									? 'text-ink-gray-9'
									: 'text-ink-gray-8',
							]"
						>
							{{ point.heading.trim() || __('New key idea') }}
						</span>
					</button>
				</li>
			</ol>

			<div
				v-if="points[open]"
				class="min-w-0 flex-1 sm:block sm:border-s sm:border-outline-gray-1 sm:ps-5"
				:class="{ hidden: !editingOnPhone }"
			>
				<button
					type="button"
					class="mb-3 flex items-center gap-1 text-p-sm text-ink-gray-7 sm:hidden"
					@click="editingOnPhone = false"
				>
					<span class="lucide-chevron-left size-4" />
					{{ __('All key ideas') }}
				</button>
				<div class="flex items-end gap-2">
					<FormControl
						v-model="points[open].heading"
						variant="outline"
						class="flex-1"
						:label="__('Key idea {0}').format(open + 1)"
					/>
					<Tooltip :text="__('Remove key idea')">
						<Button
							variant="ghost"
							:aria-label="__('Remove key idea {0}').format(open + 1)"
							:disabled="points.length <= MIN_KEY_IDEAS"
							@click="remove(open)"
						>
							<template #icon
								><span class="lucide-trash-2 size-4 text-ink-red-5"
							/></template>
						</Button>
					</Tooltip>
				</div>
				<FormControl
					v-model="points[open].body"
					type="textarea"
					variant="outline"
					class="mt-3 [&_textarea]:resize-none"
					:rows="12"
					:label="__('What Lumi teaches')"
				/>
			</div>
		</div>
		<p v-if="tooFew" class="mt-2 text-p-sm text-ink-gray-6">
			{{ __('A lesson needs at least 3 key ideas.') }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { Button, call, FormControl, toast, Tooltip } from 'frappe-ui'

export interface KeyIdea {
	heading: string
	body: string
	source?: string
}

/** A lesson with Lumi's key ideas: all of them listed, and the open one beside the list. */
const props = defineProps<{ lesson: string }>()
const points = defineModel<KeyIdea[]>('points', { required: true })

// What the server holds a lesson with Lumi to.
const MIN_KEY_IDEAS = 3
const MAX_KEY_IDEAS = 12

const open = ref(0)
const editingOnPhone = ref(false)
const full = computed(() => points.value.length >= MAX_KEY_IDEAS)
const tooFew = computed(
	() =>
		points.value.filter((point) => point.heading.trim()).length < MIN_KEY_IDEAS
)

const show = (i: number) => {
	open.value = i
	editingOnPhone.value = true
}

/** New key ideas go at the end, and the first of them opens. */
const add = (ideas: KeyIdea[]) => {
	const room = MAX_KEY_IDEAS - points.value.length
	if (!ideas.length || room <= 0) return
	const first = points.value.length
	points.value.push(...ideas.slice(0, room))
	show(first)
}

/** The key idea below opens, or the one above when the last one goes. */
const remove = (i: number) => {
	points.value.splice(i, 1)
	open.value = Math.min(i, points.value.length - 1)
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
		toast.error((err as Error).message)
	} finally {
		suggesting.value = false
	}
}
</script>
