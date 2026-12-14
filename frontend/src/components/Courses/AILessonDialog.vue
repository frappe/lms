<template>
	<!-- Wider for a lesson with Lumi: its key ideas are listed beside the open one. -->
	<FormShell
		:title="__('Change lesson')"
		:size="lesson.kind === 'lumi' ? '4xl' : 'xl'"
		@close="emit('close')"
	>
		<template #default>
			<div class="flex flex-col gap-4">
				<FormControl v-model="title" variant="outline" :label="__('Title')" />

				<KeyIdeasEditor
					v-if="lesson.kind === 'lumi'"
					v-model:points="points"
					:lesson="lesson.name"
				/>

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
import { computed, reactive, ref } from 'vue'
import { Button, call, FormControl, LoadingIndicator, toast } from 'frappe-ui'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import KeyIdeasEditor, {
	type KeyIdea,
} from '@/components/Courses/KeyIdeasEditor.vue'
import { isRewriting, rewriteCheck } from '@/utils/checkRewrite'

const props = defineProps<{ lesson: Record<string, any> }>()
const emit = defineEmits<{ close: []; saved: [course: Record<string, any>] }>()

// A copy, so closing without saving leaves the plan as it was.
const title = ref<string>(props.lesson.title || '')
const data = reactive<Record<string, any>>(
	JSON.parse(JSON.stringify(props.lesson.data || {}))
)
const points = ref<KeyIdea[]>(data.points || [])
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
// The writing goes on after this dialog closes, and toasts say when it starts and ends.
const confirmingRewrite = ref(false)
const rewriting = computed(() => isRewriting(props.lesson.name))
const rewrite = () => {
	confirmingRewrite.value = false
	void rewriteCheck({
		name: props.lesson.name,
		title: props.lesson.title,
		course: props.lesson.course,
	})
}

// A lesson with Lumi teaches at least three key ideas, as the server holds it to.
const MIN_KEY_IDEAS = 3
const tooFewIdeas = computed(
	() =>
		props.lesson.kind === 'lumi' &&
		points.value.filter((point) => point.heading.trim()).length < MIN_KEY_IDEAS
)

const save = async () => {
	saving.value = true
	try {
		if (props.lesson.kind === 'lumi')
			data.points = points.value.filter((point) => point.heading.trim())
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
