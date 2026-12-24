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

						<!-- The outline a course's own page shows; a lesson opens on the Content tab. -->
						<div v-else class="mt-4 rounded-5 border p-2">
							<CourseOutline
								:key="outlineKey"
								:courseName="ai.name"
								editorLinks
								:skeletonRows="planLessons.length"
							/>
						</div>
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
							:disabled="drafting"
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
						<!-- What the goal asks for that the material has nothing on: the plan leaves
						     it out rather than invent it, and the author can add material for it. -->
						<div
							v-if="!drafting && ai?.uncovered?.length"
							class="mt-4 text-p-sm text-ink-gray-7"
							data-testid="uncovered"
						>
							<p class="flex items-center gap-1.5 font-medium text-ink-gray-8">
								<span class="lucide-circle-alert size-4 text-ink-amber-6" />
								{{ __('Not in your material') }}
							</p>
							<ul class="mt-1.5 list-disc space-y-1 ps-5">
								<li v-for="part in ai.uncovered" :key="part">{{ part }}</li>
							</ul>
						</div>
					</section>
				</aside>
			</div>
		</template>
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
import { Button, dialog, FormControl, LoadingIndicator, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import AddMaterialMenu from '@/components/Courses/AddMaterialMenu.vue'
import CourseOutline from '@/components/CourseOutline.vue'
import MaterialList from '@/components/Courses/MaterialList.vue'
import OutcomeOptions from '@/components/Courses/OutcomeOptions.vue'
import { useOutcomeSuggestions } from '@/composables/useOutcomeSuggestions'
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
import type { CourseRecord } from '@/types'
import { resourceErrorMessage } from '@/utils/resource'

const { call } = useFrappe()

const props = defineProps<{ course: CourseRecord }>()

const ai = ref<Record<string, any> | null>(null)
const goal = ref('')
const rebuilding = ref(false)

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
// Every course save from this tab waits for the one before it: saves sent side by side refused
// each other as modified since. Each save reads its values when its turn comes, so what an earlier
// save already sent, such as the goal a blur saved before Rebuild, is not sent again.
let saving: Promise<unknown> = Promise.resolve()
const saveCourse = (values: () => Record<string, unknown>) => {
	const turn = saving.then(async () => {
		const due = ai.value ? values() : {}
		if (!Object.keys(due).length) return null
		ai.value = (
			await call.post('lms.lms.ai.api.save_ai_course', {
				course: ai.value!.name,
				values: due,
			})
		).message
		return ai.value
	})
	saving = turn.catch(() => null)
	return turn
}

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
	try {
		await saveCourse(() =>
			about.value === (ai.value?.description || '')
				? {}
				: { description: about.value }
		)
		keepFormInStep()
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	}
}

// The goal saves as the box is left, and as the tab is: a goal typed before visiting another tab
// was lost, and the rebuild after it drafted from the old one.
const goalChanged = () =>
	Boolean(ai.value) && goal.value.trim() !== (ai.value!.ai_goal || '').trim()
const goalValues = (): Record<string, unknown> =>
	goalChanged() ? { ai_goal: goal.value } : {}
const saveGoal = () =>
	saveCourse(goalValues)
		.then(keepFormInStep)
		.catch((err) => toast.error(resourceErrorMessage(err)))

/** Saves what was typed and not yet saved, with the goal, in one save. */
const saveTyped = async (values: Record<string, string>) => {
	try {
		await saveCourse(() => ({ ...values, ...goalValues() }))
		// A blur as the page moves then finds nothing left to save.
		keepFormInStep()
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	}
}

const saveCategory = async (category: string) => {
	if (!category || category === ai.value?.category) return
	try {
		await saveCourse(() => ({ category }))
		keepFormInStep()
	} catch (err) {
		toast.error(resourceErrorMessage(err))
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
		await saveCourse(() => ({ [field]: value }))
		fillHeading()
		// The page header and breadcrumb show the title too.
		if (field === 'title') props.course.reload()
	} catch (err) {
		toast.error(resourceErrorMessage(err))
		heading[field] = ai.value?.[field] || ''
	}
}

const load = async () => {
	ai.value = (
		await call.post('lms.lms.ai.api.get_ai_course', {
			course: props.course.data?.name,
		})
	).message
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

// A rebuild writes every lesson the plan made again, so it always asks first: changes made to
// them on the Content tab go, and so does the progress of learners who started.
const askToRebuild = () => {
	// A first draft replaces nothing, so it asks nothing.
	if (!planLessons.value.length) return void rebuild(false)
	const count = ai.value?.started_learners || 0
	const started = Boolean(ai.value?.started)
	const own = planLessons.value.filter((l) => l.own).length
	dialog.confirm({
		title: started
			? __('Rebuild and reset progress?')
			: __('Rebuild the plan?'),
		message: [
			__(
				'Every AI lesson is written again, and changes made to them are lost.'
			),
			started
				? count === 1
					? __(
							"One learner's progress is reset: lesson results, quiz attempts and sign-offs."
					  )
					: __(
							"{0} learners' progress is reset: lesson results, quiz attempts and sign-offs."
					  ).format(count || __('All'))
				: '',
			own === 1
				? __('The lesson you added stays.')
				: own
				? __('The {0} lessons you added stay.').format(own)
				: '',
			__("This can't be undone."),
		]
			.filter(Boolean)
			.join(' '),
		actions: [
			{
				label: started ? __('Rebuild and reset progress') : __('Rebuild'),
				theme: 'red',
				variant: 'solid',
				onClick: ({ close }: { close: () => void }) => {
					close()
					void rebuild(started)
				},
			},
		],
	})
}

const rebuild = async (resetProgress: boolean) => {
	rebuilding.value = true
	try {
		await saveCourse(goalValues)
		await call.post('lms.lms.ai.api.draft_plan', {
			course: ai.value!.name,
			reset_progress: resetProgress ? 1 : 0,
		})
		await load()
	} catch (err) {
		toast.error(resourceErrorMessage(err))
		// A refusal means the course changed under this page, such as a learner starting it.
		await load().catch(() => null)
	} finally {
		rebuilding.value = false
	}
}

// The outline loads its own copy of the lessons: a new plan, or a lesson removed, loads it again.
const outlineKey = computed(() =>
	planLessons.value.map((l) => `${l.name}:${l.title}`).join('|')
)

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
}

// A check's new questions arrive in the background: the plan loads them then.
const onCheckRewritten = (event: Event) => {
	const { course } = (event as CustomEvent).detail || {}
	if (course !== props.course.data?.name) return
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
