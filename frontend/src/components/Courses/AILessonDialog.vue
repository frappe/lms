<template>
	<FormShell :title="__('Change lesson')" size="xl" @close="emit('close')">
		<template #default>
			<div class="flex flex-col gap-4">
				<FormControl v-model="title" variant="outline" :label="__('Title')" />

				<template v-if="lesson.kind === 'lumi'">
					<div>
						<div class="divide-y divide-outline-gray-1">
							<div
								v-for="(point, i) in points"
								:key="i"
								class="flex gap-3 py-4 first:pt-0"
							>
								<div class="flex min-w-0 flex-1 flex-col gap-3">
									<FormControl
										v-model="point.heading"
										variant="outline"
										:label="__('Key idea {0}').format(i + 1)"
									/>
									<!-- Grows with its text, so nothing is cut off mid-line. -->
									<FormControl
										v-model="point.body"
										type="textarea"
										variant="outline"
										class="[&_textarea]:resize-none"
										:rows="rowsFor(point.body)"
										:label="__('What Lumi teaches')"
									/>
								</div>
								<Button
									variant="ghost"
									class="mt-6"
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

				<template v-else-if="lesson.kind === 'quiz'">
					<FormControl
						v-model="questions"
						type="number"
						variant="outline"
						:min="1"
						:max="bank"
						:label="__('Questions each learner gets')"
						:description="__('Out of {0} in the bank').format(bank)"
					/>
					<p class="text-p-base text-ink-gray-7">
						{{ __('Its questions are edited in the quiz itself.') }}
						<router-link
							:to="{ name: 'QuizForm', params: { quizID: lesson.quiz?.name } }"
							class="font-medium text-ink-gray-9 underline underline-offset-4"
						>
							{{ __('Open the quiz') }}
						</router-link>
					</p>
					<!-- A new bank replaces every question, so it is asked for twice. -->
					<p
						v-if="rewriting"
						class="flex items-center gap-2 text-p-base text-ink-gray-7"
						role="status"
					>
						<LoadingIndicator class="size-4" />
						{{ __('Writing new questions') }}
					</p>
					<div
						v-else-if="confirmingRewrite"
						class="flex flex-wrap items-center gap-2"
					>
						<span class="flex-1 text-p-base text-ink-gray-7">
							{{ __('This replaces all {0} questions.').format(bank) }}
						</span>
						<Button :label="__('Cancel')" @click="confirmingRewrite = false" />
						<Button
							variant="subtle"
							:label="__('Replace them')"
							@click="rewrite"
						/>
					</div>
					<p v-else class="text-p-base text-ink-gray-7">
						{{ __('Want different questions?') }}
						<button
							type="button"
							class="font-medium text-ink-gray-9 underline underline-offset-4"
							@click="confirmingRewrite = true"
						>
							{{ __('Write them again') }}
						</button>
					</p>
				</template>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				:label="__('Save')"
				variant="solid"
				:loading="saving"
				:disabled="!title.trim() || tooFewIdeas || badQuestions || rewriting"
				@click="save"
			/>
		</template>
	</FormShell>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref } from 'vue'
import { Button, call, FormControl, LoadingIndicator, toast } from 'frappe-ui'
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

// A check gives each learner some of its bank's questions.
const bank = computed<number>(() => props.lesson.quiz?.bank || 0)
const questions = ref<number>(props.lesson.quiz?.questions || 0)
const badQuestions = computed(
	() =>
		props.lesson.kind === 'quiz' &&
		!(Number(questions.value) >= 1 && Number(questions.value) <= bank.value)
)

// A check's questions are written again by the question writer; the quiz and its scores stay.
const confirmingRewrite = ref(false)
const rewriting = ref(false)
const REWRITE_POLL_MS = 2000
const REWRITE_LIMIT_MS = 3 * 60 * 1000
let rewritePoll: ReturnType<typeof setInterval> | null = null
const stopRewrite = () => {
	if (rewritePoll) clearInterval(rewritePoll)
	rewritePoll = null
	rewriting.value = false
}
onBeforeUnmount(stopRewrite)

const rewrite = async () => {
	confirmingRewrite.value = false
	rewriting.value = true
	try {
		const session = await call('lms.lms.ai.api.rewrite_check_questions', {
			lesson: props.lesson.name,
		})
		const gaveUpAt = Date.now() + REWRITE_LIMIT_MS
		rewritePoll = setInterval(
			() => followRewrite(session, gaveUpAt),
			REWRITE_POLL_MS
		)
	} catch (err) {
		stopRewrite()
		toast.error((err as Error).message)
	}
}

const followRewrite = async (session: string, gaveUpAt: number) => {
	try {
		const state = (await call('lms.lms.ai.api.check_questions_state', {
			session,
		})) as { running: boolean; error: string | null }
		if (state.running && Date.now() < gaveUpAt) return
		if (!rewritePoll) return
		stopRewrite()
		if (state.running)
			return toast.error(__('The questions are taking too long. Try again.'))
		if (state.error) return toast.error(state.error)
		toast.success(__('New questions written'))
		emit(
			'saved',
			await call('lms.lms.ai.api.get_ai_course', {
				course: props.lesson.course,
			})
		)
	} catch (err) {
		stopRewrite()
		toast.error((err as Error).message)
	}
}

// A textarea is as tall as its text, about 70 characters a line, so none is cut off.
const rowsFor = (text?: string) =>
	Math.min(10, Math.max(2, Math.ceil((text || '').length / 70) + 1))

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
				? await call('lms.lms.ai.api.save_ai_check', {
						lesson: props.lesson.name,
						title: title.value.trim(),
						questions: Number(questions.value),
				  })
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
