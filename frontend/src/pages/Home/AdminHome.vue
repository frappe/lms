<template>
	<!-- First time only when there is nothing at all to show: an evaluator or moderator with
	     evaluations or live classes ahead still gets them. -->
	<AdminWelcome
		v-if="canCreate && homeFetched && !items.length && !hasSchedule"
		:example="home.data?.message.example"
	/>
	<div v-else class="mx-auto flex max-w-[1080px] flex-col gap-8">
		<header>
			<h1 class="text-2xl-semibold text-ink-gray-9">
				{{ greeting(user.data?.full_name) }}
			</h1>
			<p v-if="homeFetched" class="mt-1.5 text-base text-ink-gray-6">
				{{ subtitle }}
			</p>
		</header>

		<!-- Lumi needs a model for every AI lesson, the examples' included, so this comes next. -->
		<!-- Only an admin can connect one; a course creator is told who can. -->
		<AiConnect
			v-if="aiStatus && !aiStatus.ready && canConnectAi"
			id="connect-ai"
			foldable
			source="home"
			@connected="aiStatusCall.mutate()"
		/>
		<p
			v-else-if="aiStatus && !aiStatus.ready"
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

		<p
			v-if="!canCreate && homeFetched && !items.length && !hasSchedule"
			class="text-p-base text-ink-gray-6"
		>
			{{ __('Evaluations students book with you will show up here.') }}
		</p>

		<div class="flex flex-wrap items-start gap-8">
			<section
				v-if="canCreate || items.length"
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
				</div>
				<div
					v-if="shown.length"
					class="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3"
				>
					<!-- contents: the grid lays out the cards, the wrapper only hears which one opened. -->
					<div
						v-for="(item, index) in onHome"
						:key="item.type + item.name"
						class="contents"
						@click="openedCard(item, index)"
					>
						<CourseCard
							v-if="item.type === 'Course' && item.card"
							:course="{ ...item.card, example: item.example }"
							:to="item.route"
						/>
						<BatchCard
							v-else-if="item.type === 'Batch' && item.card"
							:batch="{ ...item.card, example: item.example }"
							:to="item.route"
						/>
					</div>
				</div>
				<p v-else-if="homeFetched" class="text-p-base text-ink-gray-6">
					{{
						tab === 'Batch'
							? __('No batches yet. Run a course with a group on a schedule.')
							: __('No courses yet. Make one and it shows up here.')
					}}
				</p>
			</section>

			<aside
				v-if="liveClasses?.data?.length || evals?.data?.length"
				class="flex flex-[1_1_280px] flex-col gap-7"
			>
				<section v-if="liveClasses?.data?.length" aria-labelledby="admin-live">
					<h2
						id="admin-live"
						class="mb-2 flex h-7 items-center text-lg-semibold text-ink-gray-9"
					>
						{{ __('Upcoming Live Classes') }}
					</h2>
					<div class="flex flex-col gap-4">
						<div
							v-for="cls in liveClasses.data"
							:key="cls.name"
							class="rounded-5 border border-outline-gray-2 p-3 hover:border-outline-gray-3"
						>
							<div class="mb-1 font-semibold leading-5 text-ink-gray-9">
								{{ cls.title }}
							</div>
							<div
								v-if="cls.description"
								class="mb-4 leading-5 text-ink-gray-6"
							>
								{{ cls.description }}
							</div>
							<LiveClassCard
								:cls="cls"
								class="space-y-3"
								ended-class="text-ink-amber-7"
							/>
						</div>
					</div>
				</section>

				<section v-if="evals?.data?.length" aria-labelledby="admin-evals">
					<h2
						id="admin-evals"
						class="mb-2 flex h-7 items-center text-lg-semibold text-ink-gray-9"
					>
						{{ __('Upcoming Evaluations') }}
					</h2>
					<div class="flex flex-col gap-4">
						<component
							:is="user.data?.username ? 'router-link' : 'div'"
							v-for="evaluation in evals.data"
							:key="evaluation.name"
							:to="
								user.data?.username
									? profileRoute(
											user.data.username,
											'ProfileEvaluationSchedule'
									  )
									: undefined
							"
							class="rounded-5 border border-outline-gray-2 p-3 text-ink-gray-7 hover:border-outline-gray-3"
						>
							<div class="mb-3 font-semibold leading-5 text-ink-gray-9">
								{{ evaluation.course_title }}
							</div>
							<div class="flex flex-col gap-3">
								<div class="flex items-center gap-2">
									<span class="lucide-calendar size-4" aria-hidden="true" />
									{{ dayjs(evaluation.date).format('DD MMMM YYYY') }}
								</div>
								<div class="flex items-center gap-2">
									<span class="lucide-clock size-4" aria-hidden="true" />
									{{ formatTime(evaluation.start_time) }}
								</div>
								<div v-if="evaluation.timezone" class="flex items-center gap-2">
									<span class="lucide-globe size-4" aria-hidden="true" />
									{{ formatTimezone(evaluation.timezone, evaluation.date) }}
								</div>
								<div
									v-if="evaluation.member_name"
									class="flex items-center gap-2"
								>
									<span
										class="lucide-graduation-cap size-4"
										aria-hidden="true"
									/>
									{{ evaluation.member_name }}
								</div>
							</div>
						</component>
					</div>
				</section>
			</aside>
		</div>
	</div>
</template>
<script setup lang="ts">
import { computed, inject, reactive, ref, watch } from 'vue'
import { Button, TabButtons } from 'frappe-ui'
import { useFrappeGetCall } from '@/data'
import CourseCard from '@/components/CourseCard.vue'
import BatchCard from '@/pages/Batches/components/BatchCard.vue'
import { formatTime } from '@/utils'
import { formatTimezone } from '@/utils/timezone'
import { profileRoute } from '@/utils/routes'
import AdminWelcome from '@/pages/Home/AdminWelcome.vue'
import AiConnect from '@/components/AI/AiConnect.vue'
import LiveClassCard from '@/pages/Home/LiveClassCard.vue'
import ResumeCard from '@/pages/Home/ResumeCard.vue'
import { greeting } from '@/pages/Home/greeting'
import { useTelemetry } from '@framework/ui/telemetry/index'

type Kind = 'Course' | 'Batch'
type MadeItem = {
	type: Kind
	name: string
	title: string
	meta: string
	published: boolean
	/** The course or batch setup made, which the admin teaches but did not make. */
	example: boolean
	/** The item as its list page's card reads it. */
	card: Record<string, any> | null
	route: Record<string, unknown>
}

const props = defineProps<{
	liveClasses?: { data?: any[] }
	evals?: { data?: any[] }
}>()

const user = inject<any>('$user')
// An evaluator builds no courses.
const canCreate = Boolean(
	user.data?.is_instructor ||
		user.data?.is_moderator ||
		user.data?.is_system_manager
)
// ai_status is POST-only.
const aiStatusCall = useFrappeGetCall<{ message: { ready: boolean } }>(
	canCreate ? 'lms.lms.ai.api.ai_status' : null,
	undefined,
	undefined,
	undefined,
	'POST'
)
const aiStatus = computed(() => aiStatusCall.data.value?.message)
// lms.lms.ai.api.connect_ai checks the same: Learning admins connect AI.
const canConnectAi = computed(() =>
	Boolean(user.data?.is_moderator || user.data?.is_system_manager)
)
const dayjs = inject<any>('$dayjs')

const home = reactive(
	useFrappeGetCall<{
		message: {
			items: MadeItem[]
			resume: MadeItem | null
			scope: string
			example: unknown
		}
	}>('lms.lms.home.admin.admin_home')
)
const homeFetched = computed(() => home.data !== undefined)

const items = computed<MadeItem[]>(() => home.data?.message.items || [])
const resume = computed<MadeItem | null>(
	() => home.data?.message.resume || null
)
// Someone who runs Learning but teaches nothing sees the site's latest courses and batches.
const onSite = computed(() => home.data?.message.scope === 'site')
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
	homeFetched,
	() => {
		const kinds = new Set(items.value.map((item) => item.type))
		if (!kinds.has('Course') && kinds.has('Batch')) tab.value = 'Batch'
	},
	{ immediate: true }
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
	() =>
		homeFetched.value && Boolean(aiStatus.value || aiStatusCall.error.value),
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
			ai_ready: aiStatus.value ? Boolean(aiStatus.value.ready) : null,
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
})
</script>
