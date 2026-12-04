<template>
<<<<<<< HEAD
	<div>
		<div class="mt-10 space-y-10">
			<div v-if="evals?.data?.length">
				<div class="text-lg-semibold text-ink-gray-9 mb-3">
					{{ __('Upcoming Evaluations') }}
=======
	<!-- First time only when there is nothing at all to show: an evaluator or moderator with
	     evaluations or live classes ahead still gets them. -->
	<AdminWelcome
		v-if="home.fetched && !items.length && !hasSchedule"
		:example="home.data?.example"
	/>
	<div v-else class="mx-auto flex max-w-[1080px] flex-col gap-8">
		<header>
			<h1 class="text-2xl-semibold text-ink-gray-9">
				{{ greeting(user.data?.full_name) }}
			</h1>
			<p v-if="home.fetched" class="mt-1.5 text-base text-ink-gray-6">
				{{ subtitle }}
			</p>
		</header>

		<!-- Lumi needs a model for every AI lesson, the examples' included, so this comes next. -->
		<!-- Only an admin can connect one; a course creator is told who can. -->
		<AiConnect
			v-if="aiStatus.data && !aiStatus.data.ready && canConnectAi"
			id="connect-ai"
			foldable
			source="home"
			@connected="aiStatus.reload()"
		/>
		<p
			v-else-if="aiStatus.data && !aiStatus.data.ready"
			id="connect-ai"
			class="rounded-6 bg-surface-gray-1 px-5 py-4 text-p-base text-ink-gray-7"
		>
			{{
				__('AI is not connected yet. Ask your admin to connect an AI provider.')
			}}
		</p>

		<ResumeCard
			v-if="resume"
			:label="__('Finish your draft')"
			:title="resume.title"
			:kind="resume.type"
			:meta="resume.meta"
			:action="__('Continue editing')"
			:route="resume.route"
			@click="
				capture('home_resume_continued', {
					role: 'admin',
					kind: kindName(resume.type),
				})
			"
		/>

		<div class="flex flex-wrap items-start gap-8">
			<section
				aria-labelledby="created-by-you"
				class="min-w-0 flex-[999_1_520px]"
			>
				<div class="mb-3 flex items-center justify-between gap-3">
					<h2 id="created-by-you" class="text-lg-semibold text-ink-gray-9">
						{{
							onSite
								? __('On this site')
								: ownItems.length
								? __('Created by you')
								: __('Examples to explore')
						}}
					</h2>
					<div class="flex items-center gap-2">
						<Button
							v-if="shown.length > SHOWN_ON_HOME"
							variant="ghost"
							:label="
								onSite
									? __('View all')
									: __('View all {0}').format(shown.length)
							"
							:route="{
								name: tab === 'Batch' ? 'Batches' : 'Courses',
								query: onSite ? {} : { tab: 'created' },
							}"
							@click="capture('home_view_all_clicked', { tab: tabName })"
						/>
						<TabButtons
							:modelValue="tab"
							:options="tabs"
							@update:modelValue="switchTab"
						/>
					</div>
>>>>>>> 9ece8fe (fix(ai-courses): one AI key is enough, and the deep review's fixes)
				</div>
				<div class="grid grid-cols-1 md:grid-cols-4 gap-5">
					<component
						:is="user.data?.username ? 'router-link' : 'div'"
						v-for="evaluation in evals?.data"
						:key="evaluation.name"
						:to="profileRoute(user.data?.username, 'ProfileEvaluationSchedule')"
						class="border rounded-5 p-3 flex flex-col h-full"
						:class="
							user.data?.username
								? 'cursor-pointer hover:border-outline-gray-3'
								: ''
						"
					>
						<div class="text-ink-gray-9 text-lg-semibold leading-5 mb-3">
							{{ evaluation.course_title }}
						</div>
						<div class="text-ink-gray-7">
							<div class="flex items-center mb-3">
								<span class="lucide-calendar size-4" />
								<span class="ms-2">
									{{ dayjs(evaluation.date).format('DD MMMM YYYY') }}
								</span>
							</div>
							<div class="flex items-center mb-3">
								<span class="lucide-clock size-4" />
								<span class="ms-2">
									{{ formatTime(evaluation.start_time) }}
								</span>
							</div>
							<div v-if="evaluation.timezone" class="flex items-center mb-3">
								<span class="lucide-globe size-4" />
								<span class="ms-2">
									{{ formatTimezone(evaluation.timezone, evaluation.date) }}
								</span>
							</div>
							<div class="flex items-center">
								<span class="lucide-graduation-cap size-4" />
								<span class="ms-2">
									{{ evaluation.member_name }}
								</span>
							</div>
						</div>
					</component>
				</div>
			</div>
			<div v-if="liveClasses?.data?.length">
				<div class="text-lg-semibold text-ink-gray-9 mb-3">
					{{ __('Upcoming Live Classes') }}
				</div>
				<div class="grid grid-cols-1 md:grid-cols-4 gap-5">
					<div
						v-for="cls in liveClasses?.data"
						:key="cls.name"
						class="border hover:border-outline-gray-3 rounded-5 p-3"
					>
						<div class="text-ink-gray-9 text-lg-semibold leading-5 mb-1">
							{{ cls.title }}
						</div>
						<div class="text-ink-gray-7 leading-5 mb-4">
							{{ cls.description }}
						</div>
						<LiveClassCard
							:cls="cls"
							class="space-y-3"
							ended-class="text-ink-amber-5"
						/>
					</div>
				</div>
			</div>
		</div>

		<div v-if="createdCourses.data?.length" class="mt-10">
			<div class="flex items-center justify-between mb-3">
				<span class="text-lg-semibold text-ink-gray-9">
					{{ __('Courses Created') }}
				</span>
				<router-link
					:to="{
						name: 'Courses',
					}"
				>
					<span class="flex items-center gap-x-1 text-ink-gray-6 text-xs">
						<span>
							{{ __('See all') }}
						</span>
						<span class="lucide-move-right size-3 rtl:rotate-180" />
					</span>
				</router-link>
			</div>
			<div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
				<CourseCard
					v-for="course in createdCourses.data"
					:key="course.name"
					:course="course"
					:to="{ name: 'CourseDetail', params: { courseName: course.name } }"
				/>
			</div>
		</div>

		<div v-if="createdBatches.data?.length" class="mt-10">
			<div class="flex items-center justify-between mb-3">
				<span class="text-lg-semibold text-ink-gray-9">
					{{ __('Upcoming Batches') }}
				</span>
				<router-link
					:to="{
						name: 'Batches',
					}"
				>
					<span class="flex items-center gap-x-1 text-ink-gray-6 text-xs">
						<span>
							{{ __('See all') }}
						</span>
						<span class="lucide-move-right size-3 rtl:rotate-180" />
					</span>
				</router-link>
			</div>
			<div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
				<BatchCard
					v-for="batch in createdBatches.data"
					:key="batch.name"
					:batch="batch"
					:to="{ name: 'BatchDetail', params: { batchName: batch.name } }"
				/>
			</div>
		</div>

		<div
			v-if="!createdCourses.data?.length && !createdBatches.data?.length"
			class="flex flex-col items-center justify-center mt-60"
		>
			<span class="lucide-graduation-cap size-10 mx-auto text-ink-gray-5" />
			<div class="text-lg-semibold text-ink-gray-7 mb-1.5">
				{{ __('No courses created') }}
			</div>
			<div
				class="leading-5 text-base w-full md:w-2/5 text-base text-center text-ink-gray-7"
			>
				{{
					__(
						'There are no courses currently. Create your first course to get started!'
					)
				}}
			</div>
			<Button
				:route="{ name: 'NewCourse' }"
				class="mt-4"
				@click="setFormSource('admin_home')"
			>
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
				{{ __('New Course') }}
			</Button>
		</div>
	</div>
</template>
<script setup lang="ts">
import { Button, createResource } from 'frappe-ui'
import { inject } from 'vue'
import { formatTime } from '@/utils'
import { formatTimezone } from '@/utils/timezone'
import { profileRoute } from '@/utils/routes'
import CourseCard from '@/components/CourseCard.vue'
import { setFormSource } from '@/composables/formTracking'
import BatchCard from '@/pages/Batches/components/BatchCard.vue'
import LiveClassCard from '@/pages/Home/LiveClassCard.vue'

const user = inject<any>('$user')
const dayjs = inject<any>('$dayjs')

const props = defineProps<{
	liveClasses?: { data?: any[] }
	evals?: { data?: any[] }
}>()

<<<<<<< HEAD
const createdCourses = createResource({
	url: 'lms.lms.api.get_created_courses',
	auto: true,
})

const createdBatches = createResource({
	url: 'lms.lms.api.get_created_batches',
	auto: true,
=======
const aiStatus = createResource({ url: 'lms.lms.ai.api.ai_status', auto: true })
const user = inject<any>('$user')
// lms.lms.ai.api.connect_ai checks the same: Learning admins connect AI.
const canConnectAi = computed(() =>
	Boolean(user.data?.is_moderator || user.data?.is_system_manager)
)
const dayjs = inject<any>('$dayjs')

const home = createResource({
	url: 'lms.lms.home.admin_home',
	auto: true,
})

const items = computed<MadeItem[]>(() => home.data?.items || [])
const resume = computed<MadeItem | null>(() => home.data?.resume || null)
// Someone who runs Learning but teaches nothing sees the site's latest courses and batches.
const onSite = computed(() => home.data?.scope === 'site')
const ownItems = computed(() =>
	onSite.value ? [] : items.value.filter((item) => !item.example)
)
const hasSchedule = computed(() =>
	Boolean(props.liveClasses?.data?.length || props.evals?.data?.length)
)
const drafts = computed(() => ownItems.value.filter((item) => !item.published))

// Courses and batches are different things, so each has its own tab. Drafts sit among them,
// marked on their cards.
const tab = ref<Kind>('Course')
const tabs = [
	{ label: __('Courses'), value: 'Course' },
	{ label: __('Batches'), value: 'Batch' },
]
const shown = computed(() =>
	items.value.filter((item) => item.type === tab.value)
)
// One row: the ones touched last. The list pages hold the rest, so home never grows into a list.
const SHOWN_ON_HOME = 3
const onHome = computed(() => shown.value.slice(0, SHOWN_ON_HOME))
// Someone who has only batches lands on them.
watch(
	() => home.fetched,
	() => {
		const kinds = new Set(items.value.map((item) => item.type))
		if (!kinds.has('Course') && kinds.has('Batch')) tab.value = 'Batch'
	}
)

// Product events: which home people see and what they open from it. Kinds and counts only.
const { capture } = useTelemetry()
const kindName = (kind: Kind) => kind.toLowerCase()
const tabName = computed(() => kindName(tab.value))
const switchTab = (value: Kind) => {
	tab.value = value
	capture('home_tab_switched', { role: 'admin', tab: tabName.value })
}
const openedCard = (item: MadeItem, index: number) =>
	capture('home_card_opened', {
		kind: kindName(item.type),
		example: Boolean(item.example),
		draft: !item.published,
		position: index + 1,
	})
let viewed = false
watch(
	// Counted once, after ai_status answers or fails, so the event carries it.
	() => home.fetched && Boolean(aiStatus.data || aiStatus.error),
	(ready) => {
		if (!ready || viewed) return
		viewed = true
		const own = ownItems.value
		capture('home_viewed', {
			role: 'admin',
			state: !items.value.length
				? 'welcome'
				: onSite.value
				? 'site'
				: own.length
				? 'own_work'
				: 'examples',
			own_courses: own.filter((item) => item.type === 'Course').length,
			own_batches: own.filter((item) => item.type === 'Batch').length,
			drafts: drafts.value.length,
			has_resume: Boolean(resume.value),
			ai_ready: aiStatus.data ? Boolean(aiStatus.data.ready) : null,
		})
	},
	{ immediate: true }
)

const withinWeek = (date: string) =>
	dayjs(date).diff(dayjs().startOf('day'), 'day') < 7

const when = (date: string) => {
	const days = dayjs(date).startOf('day').diff(dayjs().startOf('day'), 'day')
	if (days === 0) return __('today')
	if (days === 1) return __('tomorrow')
	return dayjs(date).format('dddd')
}

// Remind them of what is coming up this week; otherwise, what is waiting on them.
const subtitle = computed(() => {
	const cls = props.liveClasses?.data?.find((row) => withinWeek(row.date))
	const evaluation = props.evals?.data?.find((row) => withinWeek(row.date))
	const parts: string[] = []
	if (cls)
		parts.push(
			__('Live class {0} at {1}: {2}.').format(
				when(cls.date),
				formatTime(cls.time),
				cls.title
			)
		)
	if (evaluation)
		parts.push(
			__('Evaluation for {0} {1} at {2}.').format(
				evaluation.course_title,
				when(evaluation.date),
				formatTime(evaluation.start_time)
			)
		)
	if (parts.length) return parts.join(' ')

	if (drafts.value.length)
		parts.push(
			drafts.value.length === 1
				? __('One draft is waiting for you to publish.')
				: __('{0} drafts are waiting for you to publish.').format(
						drafts.value.length
				  )
		)
	if (parts.length) return parts.join(' ')
	if (onSite.value)
		return __('See what people teach here, then start your own.')
	return ownItems.value.length
		? __('Everything you made is published. Share it and watch people learn.')
		: __('Open one to explore, then make it your own.')
>>>>>>> 9ece8fe (fix(ai-courses): one AI key is enough, and the deep review's fixes)
})
</script>
