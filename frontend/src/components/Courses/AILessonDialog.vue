<template>
	<FormShell :title="__('Change lesson')" size="xl" @close="emit('close')">
		<template #default>
			<div class="flex flex-col gap-4">
				<FormControl v-model="title" variant="outline" :label="__('Title')" />

				<template v-if="lesson.kind === 'lumi'">
					<div>
						<div class="mb-1.5 text-p-sm text-ink-gray-7">
							{{ __('Key ideas') }}
						</div>
						<div class="divide-y divide-outline-gray-1">
							<div
								v-for="(point, i) in points"
								:key="i"
								class="flex gap-3 py-3"
							>
								<span
									class="mt-1.5 w-4 shrink-0 text-p-sm tabular-nums text-ink-gray-6"
									>{{ i + 1 }}</span
								>
								<div class="flex min-w-0 flex-1 flex-col gap-2">
									<FormControl
										v-model="point.heading"
										variant="outline"
										:aria-label="__('Key idea {0}').format(i + 1)"
									/>
									<FormControl
										v-model="point.body"
										type="textarea"
										variant="outline"
										class="[&_textarea]:!resize-none"
										:rows="2"
										:aria-label="__('What Lumi teaches for it')"
									/>
								</div>
								<Button
									variant="ghost"
									:aria-label="__('Remove key idea {0}').format(i + 1)"
									:disabled="points.length <= MIN_KEY_IDEAS"
									@click="points.splice(i, 1)"
								>
									<template #icon
										><span class="lucide-x size-4 text-ink-gray-6"
									/></template>
								</Button>
							</div>
						</div>
						<Button
							variant="subtle"
							class="mt-2"
							:label="__('Add a key idea')"
							@click="points.push({ heading: '', body: '', source: '' })"
						>
							<template #prefix
								><span class="lucide-plus size-4 text-ink-gray-7"
							/></template>
						</Button>
						<p v-if="tooFewIdeas" class="mt-2 text-p-sm text-ink-gray-6">
							{{ __('A lesson needs at least 3 key ideas.') }}
						</p>
					</div>
				</template>

				<template v-else-if="lesson.kind === 'roleplay'">
					<FormControl
						v-model="data.character_role"
						variant="outline"
						:label="__('Who they talk to')"
						:placeholder="__('For example, Visitor')"
					/>
					<FormControl
						v-model="data.setting"
						type="textarea"
						variant="outline"
						class="[&_textarea]:!resize-none"
						:rows="2"
						:label="__('Where it happens')"
					/>
					<FormControl
						v-model="data.learner_task"
						type="textarea"
						variant="outline"
						class="[&_textarea]:!resize-none"
						:rows="3"
						:label="__('Their task')"
					/>
					<FormControl
						v-model="data.opening_line"
						variant="outline"
						:label="__('First line')"
					/>
					<FormControl
						v-model="data.pass_mark"
						type="number"
						variant="outline"
						class="sm:w-32"
						:label="__('Pass at')"
					/>
				</template>

				<template v-else-if="lesson.kind === 'scenario'">
					<FormControl
						v-model="data.situation"
						type="textarea"
						variant="outline"
						class="[&_textarea]:!resize-none"
						:rows="3"
						:label="__('The moment they face')"
					/>
				</template>

				<p
					v-else-if="lesson.kind === 'quiz'"
					class="text-p-base text-ink-gray-7"
				>
					{{ __('Its questions are edited in the quiz itself.') }}
					<router-link
						:to="{ name: 'QuizForm', params: { quizID: lesson.quiz?.name } }"
						class="font-medium text-ink-gray-9 underline underline-offset-4"
					>
						{{ __('Open the quiz') }}
					</router-link>
				</p>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				:label="__('Save')"
				variant="solid"
				:loading="saving"
				:disabled="!title.trim() || tooFewIdeas"
				@click="save"
			/>
		</template>
	</FormShell>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { Button, call, FormControl, toast } from 'frappe-ui'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'

interface Point {
	heading: string
	body: string
	source?: string
}

const props = defineProps<{ lesson: Record<string, any> }>()
const emit = defineEmits<{ close: []; saved: [course: Record<string, any>] }>()

// A copy, so closing without saving leaves the plan as it was.
const title = ref<string>(props.lesson.title || '')
const data = reactive<Record<string, any>>(
	JSON.parse(JSON.stringify(props.lesson.data || {}))
)
const points = reactive<Point[]>(data.points || [])
const saving = ref(false)

// A lesson with Lumi teaches at least three key ideas, as the server holds it to.
const MIN_KEY_IDEAS = 3
const tooFewIdeas = computed(
	() =>
		props.lesson.kind === 'lumi' &&
		points.filter((point) => point.heading.trim()).length < MIN_KEY_IDEAS
)

const save = async () => {
	saving.value = true
	try {
		if (props.lesson.kind === 'lumi')
			data.points = points.filter((point) => point.heading.trim())
		const course =
			props.lesson.kind === 'quiz'
				? await call('frappe.client.set_value', {
						doctype: 'Course Lesson',
						name: props.lesson.name,
						fieldname: 'title',
						value: title.value.trim(),
				  }).then(() =>
						call('lms.lms.ai.api.get_ai_course', {
							course: props.lesson.course,
						})
				  )
				: await call('lms.lms.ai.api.save_ai_lesson', {
						lesson: props.lesson.name,
						title: title.value,
						data,
				  })
		emit('saved', course)
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		saving.value = false
	}
}
</script>
