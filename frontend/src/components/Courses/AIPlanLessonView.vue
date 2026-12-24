<template>
	<div class="py-6 sm:py-10">
		<div class="mx-0 space-y-6 px-4 sm:mx-10 sm:px-20">
			<div
				v-if="!lesson"
				class="h-40 animate-pulse rounded-7 bg-surface-gray-1"
				data-testid="plan-lesson-loading"
			/>
			<template v-else>
				<!-- A quiz card names itself, so above it only the save state shows. -->
				<div
					v-if="!isQuiz || status"
					class="flex flex-wrap items-start gap-4"
					:class="{ 'justify-end': isQuiz }"
				>
					<template v-if="!isQuiz">
						<CharacterAvatar
							v-if="avatarOf(lesson)"
							:who="avatarOf(lesson)!"
							class="size-10 shrink-0"
						/>
						<span
							v-else
							class="flex size-10 shrink-0 items-center justify-center rounded-full bg-surface-gray-2"
						>
							<span :class="iconOf(lesson)" class="size-5 text-ink-gray-7" />
						</span>
						<div class="min-w-0 flex-1 basis-60">
							<!-- The last lesson only closes the course: nothing in it is changed. -->
							<h2
								v-if="lesson.kind === 'finish'"
								class="text-xl-semibold text-ink-gray-9"
							>
								{{ lesson.title }}
							</h2>
							<input
								v-else
								v-model="title"
								class="-mx-2 w-[calc(100%+1rem)] rounded-5 border-0 bg-transparent px-2 py-0.5 text-xl-semibold text-ink-gray-9 placeholder:text-ink-gray-4 hover:bg-surface-gray-1 focus:bg-surface-gray-1 focus:ring-0"
								:placeholder="__('Lesson title')"
								:aria-label="__('Lesson title')"
								data-testid="plan-lesson-title"
							/>
							<p class="mt-1 text-p-base text-ink-gray-6">
								{{ subtitleOf(lesson) }}
							</p>
						</div>
					</template>
					<span
						v-if="status"
						class="pt-1.5 text-p-sm text-ink-gray-6"
						role="status"
						data-testid="save-state"
					>
						{{ status }}
					</span>
				</div>

				<!-- Learners never read the notes: Lumi teaches each idea in a chat. So the ideas are
					listed by title, each opening on the notes Lumi teaches it from. -->
				<section v-if="lesson.kind === 'lumi'" data-testid="key-ideas">
					<div
						class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1"
					>
						<h3 class="text-base font-semibold text-ink-gray-9">
							{{ __('What {0} teaches').format(TUTOR_NAME) }}
						</h3>
						<RouterLink
							v-if="studentViewRoute"
							:to="studentViewRoute"
							:class="LINK"
							class="text-p-sm"
							data-testid="try-student-view"
						>
							{{ __('Try it in Student View') }}
						</RouterLink>
					</div>
					<p class="mt-1 text-p-sm text-ink-gray-6">
						{{ __('Learners can read these notes in the lesson') }}
					</p>
					<KeyIdeasEditor
						v-model:points="points"
						:lesson="lesson.name"
						class="mt-3"
					/>
				</section>

				<div v-else-if="lesson.kind === 'roleplay'" class="flex flex-col gap-4">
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
				</div>

				<FormControl
					v-else-if="lesson.kind === 'scenario'"
					v-model="data.situation"
					type="textarea"
					variant="outline"
					class="[&_textarea]:!resize-none"
					:rows="3"
					:label="__('The moment they face')"
				/>

				<template v-else-if="isQuiz">
					<!-- The quiz itself, as a normal lesson's quiz block shows it. -->
					<!-- A preview: an author trying the check writes no attempt of their own. -->
					<Quiz
						:key="`quiz-${savedQuestions}-${quizRevision}`"
						:quizName="lesson.quiz.name"
						preview
						isEmbeddedInLesson
					/>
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
						{{ __('Its questions are changed in the quiz itself.') }}
						<RouterLink
							:to="{ name: 'QuizForm', params: { quizID: lesson.quiz.name } }"
							:class="LINK"
						>
							{{ __('Open the quiz') }}
						</RouterLink>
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
							:class="LINK"
							@click="confirmingRewrite = true"
						>
							{{ __('Write them again') }}
						</button>
					</p>
				</template>

				<p
					v-if="lesson.kind === 'roleplay' || lesson.kind === 'scenario'"
					class="text-p-sm text-ink-gray-6"
				>
					{{ __('Made by {0}.').format(TUTOR_NAME) }}
					<RouterLink
						v-if="studentViewRoute"
						:to="studentViewRoute"
						:class="LINK"
					>
						{{ __('Try it in Student View') }}
					</RouterLink>
				</p>
			</template>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Button, FormControl, LoadingIndicator, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import KeyIdeasEditor, {
	type KeyIdea,
} from '@/components/Courses/KeyIdeasEditor.vue'
import Quiz from '@/components/Quiz.vue'
import { TUTOR_NAME } from '@/utils/characters'
import {
	CHECK_REWRITTEN,
	isRewriting,
	rewriteCheck,
} from '@/utils/checkRewrite'
import { avatarOf, iconOf, subtitleOf } from '@/utils/planLesson'
import type { PlanLesson } from '@/utils/planLesson'
import { resourceErrorMessage } from '@/utils/resource'

const { call } = useFrappe()

/**
 * A lesson the plan made, opened on the Content tab and changed there, in the plan's own fields:
 * the lesson never holds a hand edit a rebuild would lose. Changes save on their own, as a normal
 * lesson's do, and Student View runs it as a learner.
 */
const props = defineProps<{ courseName: string; lessonName: string }>()
const emit = defineEmits<{ saved: []; notPlanned: [] }>()

const LINK =
	'text-ink-gray-7 underline decoration-[var(--outline-gray-3)] underline-offset-4 hover:text-ink-gray-9'

// What the server holds a lesson with Lumi to.
const MIN_KEY_IDEAS = 3
const SAVE_AFTER_MS = 800

const lessons = ref<PlanLesson[] | null>(null)
const lesson = computed<PlanLesson | null>(
	() => lessons.value?.find((l) => l.name === props.lessonName) || null
)
const isQuiz = computed(
	() => lesson.value?.kind === 'quiz' && !!lesson.value.quiz?.name
)

// The fields being changed: a copy, filled once, so a reload after a save never undoes typing.
const title = ref('')
const data = ref<Record<string, any>>({})
const points = ref<KeyIdea[]>([])
const questions = ref<number>(0)
const bank = computed<number>(() => lesson.value?.quiz?.bank || 0)
const savedQuestions = ref<number>(0)

const fill = (from: PlanLesson) => {
	title.value = from.title || ''
	data.value = JSON.parse(JSON.stringify(from.data || {}))
	points.value = data.value.points || []
	questions.value = from.quiz?.questions || 0
	savedQuestions.value = questions.value
	saved = snapshot()
}

const snapshot = () =>
	JSON.stringify([
		title.value,
		data.value,
		points.value,
		Number(questions.value),
	])
let saved = ''

// The lesson as a learner meets it, as the Student View button opens it.
const studentViewRoute = computed(() => {
	const [chapterNumber, lessonNumber] = String(
		lesson.value?.number || ''
	).split('-')
	if (!chapterNumber || !lessonNumber) return null
	return {
		name: 'Lesson',
		params: { courseName: props.courseName, chapterNumber, lessonNumber },
		query: { studentView: 1 },
	}
})

// What the server refuses is not sent; the field says why.
const valid = computed(() => {
	if (!lesson.value || lesson.value.kind === 'finish') return false
	if (isQuiz.value) {
		const n = Number(questions.value)
		return n >= 1 && n <= bank.value
	}
	if (!title.value.trim()) return false
	if (lesson.value.kind === 'lumi')
		return points.value.filter((p) => p.heading.trim()).length >= MIN_KEY_IDEAS
	return true
})

const saving = ref(false)
const status = computed(() => {
	if (saving.value) return __('Saving')
	// Said, not dropped: a change that can't be saved stays on screen with the reason.
	if (lesson.value && !isQuiz.value && !title.value.trim())
		return __('A lesson needs a title')
	if (isQuiz.value && !valid.value)
		return __('Choose between 1 and {0} questions').format(bank.value)
	if (lesson.value?.kind === 'lumi' && !valid.value)
		return __('A lesson with {0} needs at least {1} key ideas').format(
			TUTOR_NAME,
			MIN_KEY_IDEAS
		)
	return ''
})

let timer: ReturnType<typeof setTimeout> | null = null
const save = async () => {
	timer = null
	const now = snapshot()
	if (!lesson.value || now === saved || !valid.value) return
	if (saving.value) {
		timer = setTimeout(save, SAVE_AFTER_MS)
		return
	}
	saving.value = true
	try {
		const { message: course } = isQuiz.value
			? await call.post<{ message: Record<string, any> }>(
					'lms.lms.ai.api.save_ai_check',
					{
						lesson: lesson.value.name,
						title: lesson.value.title,
						questions: Number(questions.value),
					}
			  )
			: await call.post<{ message: Record<string, any> }>(
					'lms.lms.ai.api.save_ai_lesson',
					{
						lesson: lesson.value.name,
						title: title.value.trim(),
						data: {
							...data.value,
							...(lesson.value.kind === 'lumi'
								? { points: points.value.filter((p) => p.heading.trim()) }
								: {}),
						},
					}
			  )
		saved = now
		savedQuestions.value = Number(questions.value)
		lessons.value = course?.lessons || lessons.value
		emit('saved')
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		saving.value = false
	}
}

watch(
	[title, data, points, questions],
	() => {
		if (timer) clearTimeout(timer)
		timer = setTimeout(save, SAVE_AFTER_MS)
	},
	{ deep: true }
)

// Leaving the lesson keeps a change still waiting to be sent.
onBeforeUnmount(() => {
	if (!timer) return
	clearTimeout(timer)
	void save()
})

// A check's questions are written again by the question writer; the quiz and its scores stay.
// The writing goes on in the background, and toasts say when it starts and ends.
const confirmingRewrite = ref(false)
const rewriting = computed(() => isRewriting(props.lessonName))
// Once the new questions are written, the quiz shows them, and the bank its new size. What is
// being typed is left alone: only the lesson's server copy and the quiz are fetched again.
const quizRevision = ref(0)
const onRewritten = async (event: Event) => {
	if ((event as CustomEvent).detail?.lesson !== props.lessonName) return
	try {
		const { message: course } = await call.post<{
			message: Record<string, any>
		}>('lms.lms.ai.api.get_ai_course', { course: props.courseName })
		lessons.value = course?.lessons || lessons.value
	} catch {
		// The questions are written all the same; the quiz below still remounts on them.
	}
	quizRevision.value++
}
onMounted(() => window.addEventListener(CHECK_REWRITTEN, onRewritten))
onBeforeUnmount(() => window.removeEventListener(CHECK_REWRITTEN, onRewritten))

const rewrite = () => {
	confirmingRewrite.value = false
	if (!lesson.value) return
	void rewriteCheck({
		name: lesson.value.name,
		title: lesson.value.title,
		course: lesson.value.course,
	})
}

const load = async () => {
	try {
		const { message: course } = await call.post<{
			message: Record<string, any>
		}>('lms.lms.ai.api.get_ai_course', { course: props.courseName })
		lessons.value = course?.lessons || []
		// The outline guesses a plan lesson from its icon; the plan itself has the last word,
		// and a lesson it didn't make goes back to the normal editor.
		if (!lesson.value || lesson.value.own) emit('notPlanned')
		else fill(lesson.value)
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	}
}

watch(() => props.courseName, load, { immediate: true })
</script>
