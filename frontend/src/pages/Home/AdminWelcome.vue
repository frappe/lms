<template>
	<div class="mx-auto flex max-w-[1080px] flex-col gap-8">
		<header>
			<h1 class="text-2xl-semibold text-ink-gray-9">
				{{ greeting(user.data?.full_name) }}
			</h1>
			<p class="mt-1.5 text-base text-ink-gray-6">
				{{
					__(
						'Say what people should learn, and the first version is drafted for you. You shape it from there.'
					)
				}}
			</p>
		</header>

		<!-- Nothing here works without a model. The composer waits until one is connected; the
		     card that connects it sits at the bottom, so the page first shows what Learning is. -->
		<section
			v-if="aiStatus?.ready"
			ref="composer"
			aria-labelledby="teach"
			class="rounded-8 border border-outline-gray-2 bg-surface-base transition-shadow focus-within:shadow-md"
			:class="flash ? 'ring-2 ring-outline-gray-3' : ''"
		>
			<div class="px-5 pt-4">
				<h2 id="teach" class="text-lg-semibold text-ink-gray-9">
					{{ __('What do you want to teach?') }}
				</h2>
			</div>
			<div class="px-2 pt-2" @focusin="focused = true">
				<Textarea
					ref="field"
					v-model="text"
					variant="ghost"
					class="[&_textarea]:resize-none resize-none"
					size="lg"
					:rows="2"
					:aria-label="__('What do you want to teach?')"
					:placeholder="
						__(
							'Stay calm and get everyone out safely when the fire alarm rings'
						)
					"
				/>
			</div>
			<div class="flex flex-wrap items-center gap-2 px-5 pb-4 pt-2">
				<Button
					:label="__('Add a PDF, slides or documentation')"
					:loading="busy === 'material'"
					@click="addMaterial"
				>
					<template #prefix>
						<span class="lucide-paperclip size-4" aria-hidden="true" />
					</template>
				</Button>
				<span class="text-p-sm text-ink-gray-6">
					{{ __('Lumi sticks to your material when you add it.') }}
				</span>
				<Button
					class="w-full sm:ms-auto sm:w-auto"
					variant="solid"
					:label="__('Build it with Lumi')"
					:loading="busy === 'build'"
					:disabled="!text.trim()"
					@click="buildWithLumi"
				>
					<template #prefix>
						<span class="lucide-sparkles size-4" aria-hidden="true" />
					</template>
				</Button>
			</div>
			<!-- Ideas wait until the person is in the box, so the page opens quiet. -->
			<div
				v-if="focused"
				class="flex flex-wrap gap-2 border-t border-outline-gray-1 px-5 py-3"
			>
				<Button
					v-for="idea in ideas"
					:key="idea"
					variant="outline"
					size="sm"
					class="!rounded-full"
					:label="idea"
					@click="text = idea"
				/>
			</div>
		</section>

		<section aria-labelledby="two-ways" class="flex flex-col gap-4">
			<h2 id="two-ways" class="text-lg-semibold text-ink-gray-9">
				{{ __('Two ways to teach') }}
			</h2>
			<div
				class="grid grid-cols-[repeat(auto-fit,minmax(min(340px,100%),1fr))] gap-4"
			>
				<article
					class="flex flex-col gap-3 rounded-7 border border-outline-gray-2 p-5"
				>
					<span
						class="flex size-8 items-center justify-center rounded-full bg-surface-gray-2"
						aria-hidden="true"
					>
						<span class="lucide-sparkles size-4 text-ink-gray-7" />
					</span>
					<div>
						<h3 class="text-lg-semibold text-ink-gray-9">
							{{ __('One thing people must be able to do') }}
						</h3>
						<p class="mt-1 text-p-base text-ink-gray-6">
							{{ __('Ten minutes with Lumi: a lesson, a practice, a check.') }}
						</p>
					</div>
					<Button
						class="mt-auto self-start"
						variant="subtle"
						:label="__('Start with Lumi')"
						@click="pick"
					/>
				</article>

				<article
					class="flex flex-col gap-3 rounded-7 border border-outline-gray-2 p-5"
				>
					<span
						class="flex size-8 items-center justify-center rounded-full bg-surface-gray-2"
						aria-hidden="true"
					>
						<span class="lucide-book-open size-4 text-ink-gray-7" />
					</span>
					<div>
						<h3 class="text-lg-semibold text-ink-gray-9">
							{{ __('A topic that needs depth') }}
						</h3>
						<p class="mt-1 text-p-base text-ink-gray-6">
							{{
								__('Chapters, quizzes and a certificate, at their own pace.')
							}}
						</p>
					</div>
					<div class="mt-auto flex flex-wrap items-center gap-2">
						<Button
							variant="subtle"
							:label="__('Write it yourself')"
							@click="writeCourse"
						/>
						<Button
							v-if="example"
							variant="subtle"
							:label="__('See an example course')"
							:route="example.route"
						/>
					</div>
				</article>
			</div>
		</section>

		<!-- What happens after building: three short steps, in the same voice as the cards. -->
		<section aria-labelledby="next-steps">
			<h2 id="next-steps" class="sr-only">{{ __('Then') }}</h2>
			<ol
				class="grid grid-cols-1 gap-4 rounded-7 bg-surface-gray-1 p-5 sm:grid-cols-3 sm:gap-8"
			>
				<li v-for="(step, index) in steps" :key="step.title" class="flex gap-3">
					<span
						class="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-surface-base text-p-xs font-semibold text-ink-gray-8"
					>
						{{ index + 1 }}
					</span>
					<div>
						<div class="text-base font-medium text-ink-gray-9">
							{{ step.title }}
						</div>
						<p class="mt-0.5 text-p-sm text-ink-gray-6">{{ step.text }}</p>
					</div>
				</li>
			</ol>
		</section>

		<AiConnect
			v-if="aiStatus && !aiStatus.ready && canConnectAi"
			id="connect-ai"
			ref="setupCard"
			source="home"
			:flash="flash && !aiStatus.ready"
			@connected="aiStatusCall.mutate()"
		/>
		<p
			v-else-if="aiStatus && !aiStatus.ready"
			id="connect-ai"
			ref="setupNote"
			:class="flash ? 'ring-2 ring-outline-gray-3' : ''"
			class="rounded-6 bg-surface-gray-1 px-5 py-4 text-p-base text-ink-gray-7"
		>
			{{
				__('AI is not connected yet. Ask your admin to connect an AI provider.')
			}}
		</p>
	</div>
</template>
<script setup lang="ts">
import {
	computed,
	inject,
	nextTick,
	onBeforeUnmount,
	onMounted,
	ref,
} from 'vue'
import { useRouter } from 'vue-router'
import { Button, Textarea, toast } from 'frappe-ui'
import { useFrappe, useFrappeGetCall } from '@/data'
import { greeting } from '@/pages/Home/greeting'
import AiConnect from '@/components/AI/AiConnect.vue'

type Example = {
	name: string
	title: string
	lessons: string[]
	certificate: boolean
	route: Record<string, unknown>
}

// The site's demo course, when it has one: a real course to look at instead of
// a made-up outline.
const props = defineProps<{ example?: Example | null }>()

const user = inject<any>('$user')
// lms.lms.ai.api.connect_ai checks the same: Learning admins connect AI.
const canConnectAi = computed(() =>
	Boolean(user.data?.is_moderator || user.data?.is_system_manager)
)
const router = useRouter()
const { call } = useFrappe()

const text = ref('')
const focused = ref(false)
const busy = ref<'' | 'build' | 'material'>('')
const field = ref<any>(null)

const ideas = [
	__('Calm an angry customer on a call'),
	__('Spot and report harassment at work'),
	__('Run a safety check before using a forklift'),
	__('Explain our product in two minutes'),
]

// A course built with AI, made from what was typed. Build drafts its plan straight away and
// opens it; Add material opens the new course page on it, where files are dropped first.
const startCourse = async (draft: boolean) => {
	const goal = text.value.trim()
	if (busy.value || (draft && !goal)) return
	busy.value = draft ? 'build' : 'material'
	try {
		const { message: course } = await call.post<{ message: string }>(
			'lms.lms.ai.api.create_ai_course',
			{ goal: goal || null }
		)
		if (!draft)
			return await router.push({ name: 'NewCourse', query: { ai: course } })
		await call.post('lms.lms.ai.api.draft_plan', { course })
		await router.push({
			name: 'CourseDetail',
			params: { courseName: course },
			hash: '#plan',
		})
	} catch (error: any) {
		toast.error(
			error?.messages?.[0] || __('Could not start the course. Try again.')
		)
	} finally {
		busy.value = ''
	}
}
const buildWithLumi = () => startCourse(true)
const addMaterial = () => startCourse(false)

const writeCourse = () => router.push({ name: 'NewCourse' })

const composer = ref<HTMLElement | null>(null)
const setupCard = ref<{ $el: HTMLElement } | null>(null)
const setupNote = ref<HTMLElement | null>(null)
const flash = ref(false)

// Build it with Lumi on its card takes the person to the composer: scroll there, light it up
// for a moment, put the cursor in the box. Without a model yet, it leads to the card that
// connects one instead.
const pick = () => {
	const target = aiStatus.value?.ready
		? composer.value
		: setupCard.value?.$el || setupNote.value
	target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
	flash.value = true
	setTimeout(() => (flash.value = false), 1200)
	if (aiStatus.value?.ready)
		nextTick(() =>
			composer.value?.querySelector('textarea')?.focus({ preventScroll: true })
		)
}

// Whether the site has a chat model and an embedding model. Checked again whenever this tab
// comes back into focus, since the settings open in another tab.
// ai_status is POST-only.
const aiStatusCall = useFrappeGetCall<{ message: { ready: boolean } }>(
	'lms.lms.ai.api.ai_status',
	undefined,
	undefined,
	undefined,
	'POST'
)
const aiStatus = computed(() => aiStatusCall.data.value?.message)
const recheck = () => {
	if (aiStatus.value && !aiStatus.value.ready) aiStatusCall.mutate()
}
onMounted(() => {
	window.addEventListener('focus', recheck)
	if (window.location.hash === '#connect-ai')
		setTimeout(
			() => setupCard.value?.$el?.scrollIntoView({ block: 'center' }),
			300
		)
})
onBeforeUnmount(() => window.removeEventListener('focus', recheck))

const steps = [
	{
		title: __('Build it'),
		text: __('Lumi drafts it in minutes, or you write it.'),
	},
	{
		title: __('Share it'),
		text: __('Add people and a due date. They get reminded.'),
	},
	{
		title: __('See who is ready'),
		text: __('And who is stuck, before it matters.'),
	},
]
</script>
