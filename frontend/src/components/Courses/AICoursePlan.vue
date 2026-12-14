<template>
	<div class="w-full p-5 sm:py-8">
		<div v-if="!ai" class="h-64 animate-pulse rounded-7 bg-surface-gray-1" />
		<template v-else>
			<!-- Edited in place, saved when the field is left, like a course's own heading. -->
			<InlineText
				v-model="heading.title"
				bleed
				:placeholder="__('Course title')"
				:label="__('Course title')"
				class="!py-0.5 text-3xl-semibold !leading-[1.2] text-ink-gray-9"
				@focus="focused = 'title'"
				@blur="saveHeading('title')"
				@enter="introField?.focus()"
			/>
			<!-- The drafter writes the description, so it waits until the draft lands. -->
			<InlineText
				v-if="!drafting"
				ref="introField"
				v-model="heading.short_introduction"
				bleed
				:placeholder="__('One line on what learners get out of it')"
				:label="__('Course description')"
				class="mt-2 max-w-[680px] text-p-base leading-6 text-ink-gray-7"
				@focus="focused = 'short_introduction'"
				@blur="saveHeading('short_introduction')"
			/>
			<!-- Every course needs a category to be saved, as a course's own heading asks for. -->
			<CategoryField
				class="mt-3 w-fit"
				:modelValue="ai.category"
				:missing="isMissing?.('category')"
				@update:modelValue="saveCategory"
			/>

			<div
				class="mt-8 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-14"
			>
				<div class="min-w-0 space-y-10">
					<section>
						<div
							class="flex items-baseline justify-between gap-4 border-b border-outline-gray-1 pb-3"
						>
							<h2 class="text-lg-semibold text-ink-gray-9">
								{{ __('Course content') }}
							</h2>
							<span
								v-if="planLessons.length && !drafting"
								class="text-p-base text-ink-gray-6"
							>
								{{ lessonCount }}
							</span>
						</div>

						<!-- A failed draft says so above the lessons it left in place, never instead of them. -->
						<p
							v-if="ai.draft_error && planLessons.length && !drafting"
							class="pt-4 text-p-sm text-ink-red-6"
							data-testid="draft-error-kept"
						>
							{{ ai.draft_error }}
						</p>
						<div v-if="drafting" class="py-6">
							<p class="flex items-center gap-2 text-p-base text-ink-gray-7">
								<LoadingIndicator class="size-3.5" />
								{{ __('Drafting your lessons. About a minute.') }}
							</p>
							<div
								class="mt-4 divide-y divide-outline-gray-1"
								aria-hidden="true"
							>
								<div v-for="n in 3" :key="n" class="flex gap-4 py-5">
									<div
										class="size-8 shrink-0 animate-pulse rounded-full bg-surface-gray-2"
									/>
									<div class="flex-1 space-y-2">
										<div
											class="h-3 w-1/2 animate-pulse rounded bg-surface-gray-2"
										/>
										<div
											class="h-2 w-1/3 animate-pulse rounded bg-surface-gray-1"
										/>
									</div>
								</div>
							</div>
						</div>
						<p
							v-else-if="ai.draft_error && !planLessons.length"
							class="py-6 text-p-base text-ink-red-6"
						>
							{{ ai.draft_error }}
						</p>
						<p
							v-else-if="!planLessons.length"
							class="py-6 text-p-base text-ink-gray-6"
						>
							{{
								__(
									'Say what learners should be able to do, then draft the plan.'
								)
							}}
						</p>

						<ul v-else class="divide-y divide-outline-gray-1">
							<li
								v-for="lesson in planLessons"
								:key="lesson.name"
								class="flex gap-4 py-4"
							>
								<CharacterAvatar
									v-if="avatarOf(lesson)"
									:who="avatarOf(lesson)!"
									class="size-8 shrink-0"
								/>
								<span
									v-else
									class="flex size-8 shrink-0 items-center justify-center rounded-full bg-surface-gray-2"
								>
									<span
										:class="iconOf(lesson)"
										class="size-4 text-ink-gray-7"
									/>
								</span>
								<div class="min-w-0 flex-1">
									<div class="flex items-start gap-3">
										<div class="min-w-0 flex-1">
											<div class="text-base-semibold text-ink-gray-9">
												{{ lesson.title }}
											</div>
											<div class="mt-1 text-p-base text-ink-gray-6">
												{{ subtitleOf(lesson) }}
											</div>
										</div>
										<div
											v-if="lesson.kind !== 'finish'"
											class="flex shrink-0 items-center gap-1"
										>
											<Tooltip :text="__('Change')">
												<Button
													variant="ghost"
													:aria-label="__('Change {0}').format(lesson.title)"
													@click="change(lesson)"
												>
													<template #icon>
														<span
															class="lucide-pencil size-4 text-ink-gray-7"
														/>
													</template>
												</Button>
											</Tooltip>
											<Tooltip :text="__('Remove')">
												<Button
													variant="ghost"
													:aria-label="__('Remove {0}').format(lesson.title)"
													:loading="removing === lesson.name"
													@click="confirmRemove(lesson)"
												>
													<template #icon>
														<span
															class="lucide-trash-2 size-4 text-ink-red-5"
														/>
													</template>
												</Button>
											</Tooltip>
										</div>
									</div>
									<ol
										v-if="lesson.kind === 'lumi' && lesson.data?.points?.length"
										class="mt-3 space-y-1.5 text-p-base text-ink-gray-8"
									>
										<li
											v-for="(point, i) in lesson.data.points"
											:key="i"
											class="flex gap-3"
										>
											<span class="w-4 shrink-0 tabular-nums text-ink-gray-6">{{
												i + 1
											}}</span>
											<span>{{ point.heading }}</span>
										</li>
									</ol>
								</div>
							</li>
						</ul>
					</section>

					<!-- What learners read under the course content, as a course's own page shows it. -->
					<section v-if="!drafting" class="space-y-3">
						<h2 :id="aboutId" class="text-lg-semibold text-ink-gray-9">
							{{ __('About this course') }}
						</h2>
						<RichTextField
							bleed
							:modelValue="about"
							:ariaLabelledby="aboutId"
							:placeholder="
								__(
									'Describe what the course covers, who it is for and what learners can do at the end.'
								)
							"
							:missing="isMissing?.('description')"
							@update:modelValue="onAbout"
						/>
					</section>
				</div>

				<aside class="space-y-10">
					<section>
						<div class="flex items-center justify-between gap-3">
							<h2 class="text-lg-semibold text-ink-gray-9">
								{{ __('Material') }}
							</h2>
							<AddMaterialMenu
								:ensureCourse="ensureCourse"
								@changed="onMaterialChanged"
							/>
						</div>
						<p
							v-if="!ai.sources.length"
							class="mt-2 text-p-base text-ink-gray-6"
						>
							{{ __('Add a file, a web page or a course to teach from.') }}
						</p>
						<MaterialList
							class="mt-2"
							:showAdd="false"
							:files="ai.files"
							:sources="ai.sources"
							:ensureCourse="ensureCourse"
							@changed="onMaterialChanged"
						/>
					</section>
					<section>
						<h2 class="text-lg-semibold text-ink-gray-9">
							{{ __('What should learners be able to do?') }}
						</h2>
						<FormControl
							v-model="goal"
							type="textarea"
							variant="subtle"
							class="mt-3 [&_textarea]:!resize-none [&_textarea]:!px-3 [&_textarea]:!py-2.5 [&_textarea]:!text-p-base"
							:rows="goalRows"
							:aria-label="__('What should learners be able to do?')"
							@blur="saveGoal"
						/>
						<!-- Goals drafted from the material, under the box: offered when new material is
						     read, or on asking. The plan's button comes after them, on its own line; on a
						     course learners have started it asks first, since the new plan undoes their
						     progress. -->
						<template v-if="ai.sources.length">
							<p
								v-if="suggesting"
								class="mt-2 flex items-center gap-2 text-p-sm text-ink-gray-6"
								role="status"
							>
								<LoadingIndicator class="size-3.5" />
								{{ __('Drafting goals from your material') }}
							</p>
							<template v-else-if="goalOptions.length">
								<p class="mt-2 text-p-sm text-ink-gray-6">
									{{ __('Drafted from your material') }}
								</p>
								<OutcomeOptions
									class="mt-1"
									wrap
									:options="goalOptions"
									data-testid="goal-options"
									@pick="pickGoal"
								/>
							</template>
							<p v-else class="mt-2 text-p-sm text-ink-gray-6">
								{{ suggestError || __('Need a starting point?') }}
								<button
									type="button"
									class="font-medium text-ink-gray-8 underline decoration-[var(--outline-gray-3)] underline-offset-2 hover:text-ink-gray-9 disabled:cursor-not-allowed disabled:opacity-50"
									:disabled="reading"
									data-testid="suggest-goals"
									@click="suggestGoals"
								>
									{{ __('Suggest from my material') }}
								</button>
							</p>
						</template>
						<Button
							class="mt-4"
							:loading="rebuilding"
							:disabled="drafting || !goal.trim()"
							data-testid="rebuild"
							@click="askToRebuild"
						>
							<template #prefix
								><span class="lucide-sparkles size-4"
							/></template>
							{{
								planLessons.length
									? __('Rebuild the plan')
									: __('Draft the plan')
							}}
						</Button>
					</section>
				</aside>
			</div>
		</template>

		<AILessonDialog
			v-if="editing"
			:lesson="editing"
			@close="editing = null"
			@saved="onSaved"
		/>
	</div>
</template>

<script setup lang="ts">
import {
	computed,
	onBeforeUnmount,
	onMounted,
	reactive,
	ref,
	useId,
	useTemplateRef,
	watch,
} from 'vue'
import {
	Button,
	call,
	FormControl,
	LoadingIndicator,
	toast,
	Tooltip,
} from 'frappe-ui'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import AddMaterialMenu from '@/components/Courses/AddMaterialMenu.vue'
import MaterialList from '@/components/Courses/MaterialList.vue'
import OutcomeOptions from '@/components/Courses/OutcomeOptions.vue'
import { useOutcomeSuggestions } from '@/composables/useOutcomeSuggestions'
import AILessonDialog from '@/components/Courses/AILessonDialog.vue'
import CategoryField from '@/components/InlineEdit/CategoryField.vue'
import InlineText from '@/components/InlineEdit/InlineText.vue'
import RichTextField from '@/components/InlineEdit/RichTextField.vue'
import { isReading } from '@/utils/aiCourse'
import { injectCourseForm } from '@/composables/useRecordForm'
import { takeFromServer } from '@/utils/courseForm'
import { CHECK_REWRITTEN } from '@/utils/checkRewrite'
import {
	BEFORE_COURSE_MOVE,
	COURSE_BUSY,
	type BeforeCourseMove,
} from '@/utils/courseRename'
import { createDialog } from '@/utils/dialogs'
import { CAST_NAMES, TUTOR_NAME, isCastKey } from '@/utils/characters'
import type { CharacterKey } from '@/utils/characters'
import type { CourseDetails, Resource } from '@/types'

const props = defineProps<{ course: Resource<CourseDetails | null> }>()

const ai = ref<Record<string, any> | null>(null)
const goal = ref('')
const rebuilding = ref(false)
const editing = ref<Record<string, any> | null>(null)

const drafting = computed(() => ai.value?.status === 'Drafting')
const planLessons = computed<Record<string, any>[]>(
	() => ai.value?.lessons || []
)

// The box grows with the goal, about 40 characters a line in this column, up to 5 lines; a longer
// goal scrolls inside it, so the suggestions below stay in view.
const goalRows = computed(() =>
	Math.min(5, Math.max(3, Math.ceil(goal.value.length / 40)))
)

const lessonCount = computed(() => {
	const count = planLessons.value.filter((l) => l.kind !== 'finish').length
	const minutes = ai.value?.estimated_minutes
	const lessons = count === 1 ? __('1 lesson') : __('{0} lessons').format(count)
	return minutes
		? __('{0} · about {1} minutes').format(lessons, minutes)
		: lessons
})

const avatarOf = (lesson: Record<string, any>): CharacterKey | null => {
	if (lesson.kind === 'lumi') return 'lumi'
	if (lesson.kind === 'roleplay' && isCastKey(lesson.data?.cast))
		return lesson.data.cast
	return null
}

const iconOf = (lesson: Record<string, any>): string =>
	({
		quiz: 'lucide-circle-check',
		scenario: 'lucide-signpost',
		finish: 'lucide-flag',
		roleplay: 'lucide-messages-square',
	}[lesson.kind as string] || 'lucide-file-text')

const subtitleOf = (lesson: Record<string, any>): string => {
	const data = lesson.data || {}
	const minutes = data.minutes ? __('{0} min').format(data.minutes) : ''
	if (lesson.kind === 'lumi')
		return [
			__('Lesson with {0}').format(TUTOR_NAME),
			(data.points || []).length === 1
				? __('1 key idea')
				: __('{0} key ideas').format((data.points || []).length),
			minutes,
		]
			.filter(Boolean)
			.join(' · ')
	if (lesson.kind === 'roleplay') {
		const name = isCastKey(data.cast) ? CAST_NAMES[data.cast] : data.character
		return [
			name ? __('Role-play with {0}').format(name) : __('Role-play'),
			data.exchanges ? __('{0} replies').format(data.exchanges) : '',
			__('pass at {0}%').format(data.pass_mark || 70),
		]
			.filter(Boolean)
			.join(' · ')
	}
	if (lesson.kind === 'scenario')
		return [__('Scenario'), minutes].filter(Boolean).join(' · ')
	if (lesson.kind === 'quiz')
		return __('Quiz · {0} questions · pass at {1}%').format(
			lesson.quiz?.questions,
			lesson.quiz?.passing_percentage
		)
	if (lesson.kind === 'lesson') return __('Text lesson')
	return __('How it went, and what is left')
}

// The course exists already; the material components take a getter because the new course
// page makes its course on the first thing added. Defined here: templates have no Promise.
const ensureCourse = () => Promise.resolve(ai.value!.name)

type HeadingField = 'title' | 'short_introduction'
const heading = reactive<Record<HeadingField, string>>({
	title: '',
	short_introduction: '',
})
const focused = ref<HeadingField | null>(null)
const introField = useTemplateRef<{ focus: () => void }>('introField')

// What this tab saved, or the drafter wrote, goes into the Settings form's copy too, so that
// tab shows it and does not take it for a change of its own.
const form = injectCourseForm()
const FORM_FIELDS = [
	'title',
	'short_introduction',
	'category',
	'description',
	'ai_goal',
]
const keepFormInStep = () => {
	if (!ai.value) return
	const course = ai.value
	takeFromServer(
		form?.resource,
		Object.fromEntries(FORM_FIELDS.map((field) => [field, course[field]]))
	)
}
const isMissing = form?.isMissing

// The longer description learners read, saved once typing stops. Its text stays as typed while
// the draft's polling brings new values.
const aboutId = useId()
const about = ref('')
let aboutTimer: ReturnType<typeof setTimeout> | null = null
const onAbout = (value: string) => {
	about.value = value
	if (aboutTimer) clearTimeout(aboutTimer)
	aboutTimer = setTimeout(saveAbout, 800)
}
const saveAbout = async () => {
	aboutTimer = null
	if (about.value === (ai.value?.description || '')) return
	try {
		ai.value = await call('lms.lms.ai.api.save_ai_course', {
			course: ai.value!.name,
			values: { description: about.value },
		})
		keepFormInStep()
	} catch (err) {
		toast.error((err as Error).message)
	}
}

// The goal saves as the box is left, and as the tab is: a goal typed before visiting another tab
// was lost, and the rebuild after it drafted from the old one.
const goalChanged = () =>
	Boolean(ai.value) && goal.value.trim() !== (ai.value!.ai_goal || '').trim()
// A goal save still on its way: the saves that follow wait for it, since saves sent side by side
// refused each other as modified since.
let goalSaving: Promise<void> | null = null
const saveGoal = () => {
	if (goalSaving || !goalChanged()) return
	goalSaving = call('lms.lms.ai.api.save_ai_course', {
		course: ai.value!.name,
		values: { ai_goal: goal.value },
	})
		.then((saved) => {
			ai.value = saved as Record<string, any>
			keepFormInStep()
		})
		.catch((err: Error) => toast.error(err.message))
		.finally(() => (goalSaving = null))
}

/** Saves what was typed and not yet saved, with the goal, in one save after any goal save. */
const saveTyped = async (values: Record<string, string>) => {
	await goalSaving
	if (goalChanged()) values.ai_goal = goal.value
	if (!ai.value || !Object.keys(values).length) return
	try {
		ai.value = await call('lms.lms.ai.api.save_ai_course', {
			course: ai.value.name,
			values,
		})
		// A blur as the page moves then finds nothing left to save.
		keepFormInStep()
	} catch (err) {
		toast.error((err as Error).message)
	}
}

const saveCategory = async (category: string) => {
	if (!category || category === ai.value?.category) return
	try {
		ai.value = await call('lms.lms.ai.api.save_ai_course', {
			course: ai.value!.name,
			values: { category },
		})
		keepFormInStep()
	} catch (err) {
		toast.error((err as Error).message)
	}
}

// A field being typed in keeps its text while the draft's polling brings new values.
const fillHeading = () => {
	for (const field of ['title', 'short_introduction'] as HeadingField[])
		if (focused.value !== field) heading[field] = ai.value?.[field] || ''
	if (!aboutTimer) about.value = ai.value?.description || ''
	keepFormInStep()
}

const saveHeading = async (field: HeadingField) => {
	focused.value = null
	const value = heading[field].trim()
	if (value === (ai.value?.[field] || '')) return
	try {
		ai.value = await call('lms.lms.ai.api.save_ai_course', {
			course: ai.value!.name,
			values: { [field]: value },
		})
		fillHeading()
		// The page header and breadcrumb show the title too.
		if (field === 'title') props.course.reload()
	} catch (err) {
		toast.error((err as Error).message)
		heading[field] = ai.value?.[field] || ''
	}
}

const load = async () => {
	ai.value = await call('lms.lms.ai.api.get_ai_course', {
		course: props.course.data?.name,
	})
	fillHeading()
	if (!goal.value) goal.value = ai.value?.ai_goal || ''
}

// While the plan is drafted, look again every three seconds; the page fills in when it lands.
let poll: ReturnType<typeof setTimeout> | null = null
watch(drafting, (now) => {
	if (now) return watchDrafting()
	// A plan that named the course moved it: the page asks for the new name instead of reloading
	// the old one, which is gone and would leave the page without its plan.
	if (ai.value?.name && ai.value.name !== props.course.data?.name)
		window.dispatchEvent(new Event(COURSE_BUSY))
	else props.course.reload()
})
let unmounted = false
const watchDrafting = () => {
	if (poll) clearTimeout(poll)
	poll = setTimeout(async () => {
		// A failed look is tried again, so the page never waits on a draft forever.
		await load().catch(() => null)
		if (!unmounted && drafting.value) watchDrafting()
	}, 3000)
}

// Rebuilding a course learners have started undoes their progress, so it asks first.
const askToRebuild = () => {
	const count = ai.value?.started_learners || 0
	if (!ai.value?.started) return rebuild(false)
	createDialog({
		title: __('Rebuild and reset progress?'),
		message:
			count === 1
				? __(
						"The course gets a new plan, and 1 learner's progress is undone: lesson results, quiz attempts and sign-offs. This can't be undone."
				  )
				: __(
						"The course gets a new plan, and {0} learners' progress is undone: lesson results, quiz attempts and sign-offs. This can't be undone."
				  ).format(count || __('all')),
		actions: [
			{
				label: __('Rebuild and reset progress'),
				theme: 'red',
				variant: 'solid',
				onClick: ({ close }: { close: () => void }) => {
					close()
					void rebuild(true)
				},
			},
		],
	})
}

const rebuild = async (resetProgress: boolean) => {
	rebuilding.value = true
	try {
		await call('lms.lms.ai.api.save_ai_course', {
			course: ai.value!.name,
			values: { ai_goal: goal.value },
		})
		await call('lms.lms.ai.api.draft_plan', {
			course: ai.value!.name,
			reset_progress: resetProgress ? 1 : 0,
		})
		await load()
	} catch (err) {
		toast.error((err as Error).message)
		// A refusal means the course changed under this page, such as a learner starting it.
		await load().catch(() => null)
	} finally {
		rebuilding.value = false
	}
}

const change = (lesson: Record<string, any>) => {
	editing.value = lesson
}

// Removing takes the lesson, and what learners did in it, out of the course, so it asks first.
const removing = ref<string | null>(null)
const confirmRemove = (lesson: Record<string, any>) =>
	createDialog({
		title: __('Remove {0}?').format(lesson.title),
		message: __(
			'It leaves the plan, with any progress learners made in it. This cannot be undone.'
		),
		actions: [
			{
				label: __('Remove'),
				theme: 'red',
				variant: 'solid',
				onClick: async ({ close }: { close: () => void }) => {
					close()
					await remove(lesson.name)
				},
			},
		],
	})

const remove = async (lesson: string) => {
	removing.value = lesson
	try {
		ai.value = await call('lms.lms.ai.api.remove_ai_lesson', { lesson })
		props.course.reload()
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		removing.value = null
	}
}

const onSaved = (next: Record<string, any>) => {
	ai.value = next
	fillHeading()
	editing.value = null
	props.course.reload()
}

// While material is read, look again every two seconds: the list says Reading until it is done,
// and a file's link and Try again need the course's files as they are now.
const reading = computed(() => isReading(ai.value?.sources || []))
let readingPoll: ReturnType<typeof setTimeout> | null = null
const watchReading = () => {
	if (readingPoll) clearTimeout(readingPoll)
	readingPoll = setTimeout(async () => {
		await load().catch(() => null)
		if (!unmounted && reading.value) watchReading()
	}, 2000)
}
// Material read while the page is open brings goals drafted from all of it; picking one only
// fills the box, and the plan changes when the author rebuilds it.
const {
	options: goalOptions,
	suggesting,
	error: suggestError,
	suggest,
	clear: clearGoals,
} = useOutcomeSuggestions()
const suggestGoals = () => {
	if (ai.value && ai.value.sources.length) void suggest(ai.value.name)
}
const pickGoal = (outcome: string) => {
	goal.value = outcome
	clearGoals()
}
watch(reading, (now, was) => {
	if (now) watchReading()
	else if (was) suggestGoals()
})
// Drafting or reading can end in a rename: the course page asks for the name while they run.
watch(
	() => drafting.value || reading.value,
	(busy) => busy && window.dispatchEvent(new Event(COURSE_BUSY))
)

const onMaterialChanged = (sources: Record<string, any>[]) => {
	ai.value!.sources = sources
	clearGoals()
	void load()
}

// Before the page moves to a renamed course, text still waiting to be saved is saved: the save
// follows the old name to the new one.
const onBeforeMove = (event: Event) => {
	const { wait } = (event as BeforeCourseMove).detail
	// Everything typed and not yet saved goes in one save: saves sent side by side refused each
	// other as modified since.
	const values: Record<string, string> = {}
	if (aboutTimer) {
		clearTimeout(aboutTimer)
		aboutTimer = null
		if (about.value !== (ai.value?.description || ''))
			values.description = about.value
	}
	if (focused.value) {
		const value = heading[focused.value].trim()
		if (value !== (ai.value?.[focused.value] || ''))
			values[focused.value] = value
	}
	wait(saveTyped(values))
	// A lesson open in Change keeps the page until it is saved or closed.
	if (editing.value)
		wait(
			new Promise<void>((resolve) => {
				const stop = watch(editing, (open) => {
					if (open) return
					stop()
					resolve()
				})
			})
		)
}

// A check's new questions arrive after its dialog may have closed: the plan loads them then.
// A dialog still open on that check closes, as a save does: it held the old bank's count.
const onCheckRewritten = (event: Event) => {
	const { course, lesson } = (event as CustomEvent).detail || {}
	if (course !== props.course.data?.name) return
	if (editing.value?.name === lesson) editing.value = null
	void load()
}

onMounted(async () => {
	window.addEventListener(CHECK_REWRITTEN, onCheckRewritten)
	window.addEventListener(BEFORE_COURSE_MOVE, onBeforeMove)
	await load()
	if (drafting.value) watchDrafting()
	if (reading.value) watchReading()
})
onBeforeUnmount(() => {
	// Text typed just before leaving the tab is still saved, in one save: saves sent side by side
	// refused each other as modified since.
	const values: Record<string, string> = {}
	if (aboutTimer) {
		clearTimeout(aboutTimer)
		aboutTimer = null
		if (about.value !== (ai.value?.description || ''))
			values.description = about.value
	}
	void saveTyped(values)
	unmounted = true
	window.removeEventListener(CHECK_REWRITTEN, onCheckRewritten)
	window.removeEventListener(BEFORE_COURSE_MOVE, onBeforeMove)
	if (poll) clearTimeout(poll)
	if (readingPoll) clearTimeout(readingPoll)
})
</script>
