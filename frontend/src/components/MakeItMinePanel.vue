<template>
	<!-- z-[1]: above the page, below any open dialog, as ContinueCoursePanel. -->
	<template v-if="!visible" />
	<button
		v-else-if="collapsed"
		type="button"
		class="fixed z-[1] flex items-center gap-2 rounded-full border bg-surface-base py-1.5 pe-3.5 ps-1.5 text-base font-medium text-ink-gray-9 shadow-lg hover:bg-surface-gray-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
		:class="corner"
		@click="expand"
	>
		<CharacterAvatar
			who="lumi"
			:mood="working ? 'think' : 'happy'"
			class="size-7"
		/>
		{{ pillLabel }}
	</button>
	<aside
		v-else
		:aria-label="offer"
		class="fixed z-[1] rounded-[14px] border bg-surface-base text-base text-ink-gray-9 shadow-xl"
		:class="[corner, isMobile ? 'start-3' : 'w-[360px]']"
	>
		<!-- The × sits over the corner, so only the title makes room for it. -->
		<div class="relative flex items-start gap-3 px-4 pt-4">
			<CharacterAvatar
				who="lumi"
				:mood="working ? 'think' : 'happy'"
				class="size-9 shrink-0"
			/>
			<div class="flex min-w-0 flex-1 flex-col gap-1">
				<div class="pe-8 font-semibold">{{ heading }}</div>
				<div class="text-p-sm text-ink-gray-6">{{ subheading }}</div>
			</div>
			<Button
				variant="ghost"
				class="!absolute end-3 top-3"
				:aria-label="__('Hide')"
				@click="collapse"
			>
				<template #icon>
					<span class="lucide-x size-4" aria-hidden="true" />
				</template>
			</Button>
		</div>

		<form
			v-if="!copy && !connectStep"
			class="flex flex-col"
			@submit.prevent="start"
		>
			<div class="flex flex-col gap-1.5 px-4 pt-4">
				<label for="make-it-mine-goal" class="text-xs text-ink-gray-6">
					{{ __('What should your learners be able to do?') }}
				</label>
				<Textarea
					id="make-it-mine-goal"
					v-model="goal"
					:rows="2"
					class="[&_textarea]:resize-none"
					:placeholder="__('Handle a refund request calmly')"
					@keydown.enter.exact.prevent="start"
				/>
			</div>
			<div
				class="mt-4 flex items-center justify-between gap-3 border-t px-4 py-3"
			>
				<!-- A batch runs courses; the material belongs to the course, made from the course pages. -->
				<FileUploader
					v-if="!isBatch"
					class="min-w-0"
					:fileTypes="MATERIAL_TYPES"
					:private="true"
					@success="(file: { file_url: string; file_name: string }) => (document = file)"
				>
					<template #default="{ openFileSelector, uploading }">
						<button
							v-if="document"
							type="button"
							class="flex min-w-0 max-w-full items-center gap-1.5 text-p-sm text-ink-gray-8"
							:title="__('Remove')"
							@click="document = null"
						>
							<span
								class="lucide-file-text size-4 shrink-0"
								aria-hidden="true"
							/>
							<span class="truncate">{{ document.file_name }}</span>
							<span
								class="lucide-x size-3.5 shrink-0 text-ink-gray-5"
								aria-hidden="true"
							/>
						</button>
						<Button
							v-else
							variant="ghost"
							class="-ms-2"
							:loading="uploading"
							:label="__('Add a document')"
							@click="openFileSelector"
						>
							<template #prefix>
								<span class="lucide-paperclip size-4" aria-hidden="true" />
							</template>
						</Button>
					</template>
				</FileUploader>
				<Button
					type="submit"
					variant="solid"
					class="ms-auto shrink-0"
					:label="__('Make it mine')"
					:disabled="!goal.trim()"
					:loading="starting"
				/>
			</div>
		</form>

		<!-- No AI provider yet: an admin connects one here, and the course starts once the key works. -->
		<div v-else-if="!copy" class="flex flex-col gap-4 px-4 pb-4 pt-4">
			<div
				class="flex items-start gap-1 rounded-7 bg-surface-gray-2 py-1 pe-1 ps-3 text-p-sm text-ink-gray-8"
			>
				<span class="min-w-0 flex-1 py-1">{{ goal }}</span>
				<Button
					variant="ghost"
					:aria-label="__('Change')"
					@click="connectStep = false"
				>
					<template #icon>
						<span class="lucide-pencil size-4" aria-hidden="true" />
					</template>
				</Button>
			</div>
			<AiConnect
				stacked
				heading-id="make-it-mine-connect"
				source="make_it_mine"
				@connected="start"
			/>
		</div>

		<div v-else class="flex flex-col gap-3 px-4 pb-4 pt-4">
			<div
				class="rounded-7 bg-surface-gray-2 px-3 py-2 text-p-sm text-ink-gray-8"
			>
				{{ copy.goal }}
			</div>
			<template v-if="status === 'Ready'">
				<Button
					variant="solid"
					:label="isBatch ? __('Open your batch') : __('Open your course')"
					@click="openCopy"
				/>
			</template>
			<template v-else-if="error">
				<p class="text-p-sm text-ink-red-4">{{ error }}</p>
				<Button :label="__('Start again')" @click="forget" />
			</template>
			<template v-else>
				<div class="flex items-center gap-2.5 text-p-base text-ink-gray-8">
					<span
						class="lucide-loader-circle size-4 shrink-0 animate-spin text-ink-gray-6"
						aria-hidden="true"
					/>
					{{
						status === 'Reading'
							? __('Reading your document')
							: __('Writing your lessons')
					}}
				</div>
				<p class="text-p-sm text-ink-gray-6">
					{{ __('Keep exploring. It opens when ready.') }}
				</p>
			</template>
		</div>
	</aside>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button, FileUploader, Textarea, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import { useTelemetry } from '@framework/ui/telemetry/index'
import AiConnect from '@/components/AI/AiConnect.vue'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import { useScreenSize } from '@/utils/composables'
import { MATERIAL_TYPES } from '@/utils/aiCourse'
import { helpOpen } from '@/utils/help'

const { call } = useFrappe()

/** On the example course, its lessons and the example batch: one sentence turns the example into
 * the admin's own course, drafted by Lumi in the background while they keep exploring. */
const props = defineProps<{
	user: string
	/** The page on screen is the example course, one of its lessons, or the example batch, and the
	 * admin has no course of their own yet. */
	onExample: boolean
	/** The page on screen is the example batch: the offer makes a batch, with its own course. */
	onBatch: boolean
	/** The user runs Learning, so they can connect the AI provider themselves. */
	canConnectAi?: boolean
}>()
// Whether the panel is on screen, so the other panel for that corner can make way.
const shown = defineModel<boolean>('shown', { default: false })

const route = useRoute()
const router = useRouter()
const { isMobile } = useScreenSize()
const { capture } = useTelemetry()

// The course being made outlives the page: it is kept per user, so a reload or another tab
// picks up the same draft.
type Copy = { course: string; batch?: string; goal: string }
const copyKey = `lms-example-copy:${props.user}`
const collapsedKey = `lms-example-panel-collapsed:${props.user}`
// Storage can be refused outright, so each is reached inside the try.
const local = () => localStorage
const session = () => sessionStorage
const copy = ref<Copy | null>(read(copyKey, local))

function read(key: string, store: () => Storage) {
	try {
		return JSON.parse(store().getItem(key) || 'null')
	} catch {
		return null
	}
}
function write(key: string, value: unknown, store: () => Storage) {
	try {
		if (value === null) store().removeItem(key)
		else store().setItem(key, JSON.stringify(value))
	} catch {
		/* kept for this page load only */
	}
}

// A lesson needs its whole page, and a phone has little room: the panel waits as a pill there.
const inLesson = computed(() => route.name === 'Lesson')
const hidden = ref<boolean | null>(read(collapsedKey, session))
const collapsed = computed(() =>
	hidden.value === null ? inLesson.value || isMobile.value : hidden.value
)
function collapse() {
	hidden.value = true
	write(collapsedKey, true, session)
	capture('make_it_mine_closed', { kind: offerKind.value })
}
function expand() {
	hidden.value = false
	write(collapsedKey, false, session)
}

// The phone keeps a tab bar at the bottom; a lesson keeps its composer and buttons there.
// Help sits in the same corner on desktop; the panel moves beside it.
const corner = computed(() => [
	helpOpen.value && !isMobile.value ? 'end-[22.25rem]' : 'end-3 sm:end-5',
	isMobile.value ? 'bottom-20' : inLesson.value ? 'bottom-24' : 'bottom-5',
])

const goal = ref('')
const document = ref<{ file_url: string; file_name: string } | null>(null)
const starting = ref(false)

// Lumi writes with the site's AI provider. An admin on a site without one connects it here,
// goal kept, rather than reading an error about a screen they have never opened.
type AiStatus = { ready: boolean }
const ai = ref<AiStatus | null>(null)
const connectStep = ref(false)

async function aiReady() {
	if (!props.canConnectAi || ai.value?.ready) return true
	ai.value = (await call.post('lms.lms.ai.api.ai_status')).message
	return Boolean(ai.value?.ready)
}

// Also runs after the key is connected, to carry on with the goal.
async function start() {
	if (!goal.value.trim() || starting.value) return
	starting.value = true
	try {
		connectStep.value = !(await aiReady())
		if (connectStep.value) return
		const args = { goal: goal.value.trim(), file_url: document.value?.file_url }
		const made = props.onBatch
			? (await call.post('lms.lms.ai.api.make_example_batch_mine', args))
					.message
			: {
					course: (await call.post('lms.lms.ai.api.make_example_mine', args))
						.message,
			  }
		copy.value = { ...made, goal: goal.value.trim() }
		write(copyKey, copy.value, local)
		status.value = document.value ? 'Reading' : 'Drafting'
		poll()
	} catch (e: any) {
		toast.error(
			e?.messages?.[0] || e?.message || __('Could not start your course')
		)
	} finally {
		starting.value = false
	}
}

const status = ref<string>('Drafting')
const error = ref<string | null>(null)
let timer: ReturnType<typeof setTimeout> | null = null

async function poll() {
	if (!copy.value) return
	try {
		const state = (
			await call.post('lms.lms.ai.api.example_copy_state', {
				course: copy.value.course,
				batch: copy.value.batch,
			})
		).message
		status.value = state.status
		error.value = state.error || null
		// Once the plan lands the course takes a name from its title; the panel follows it there.
		if (state.course && state.course !== copy.value.course) {
			copy.value = { ...copy.value, course: state.course }
			write(copyKey, copy.value, local)
		}
	} catch {
		// The course was deleted, or the user can no longer build it: start over.
		forget()
		return
	}
	if (status.value !== 'Ready' && !error.value) timer = setTimeout(poll, 4000)
}
if (copy.value) poll()
onBeforeUnmount(() => timer && clearTimeout(timer))

// Once a course is on its way, the panel follows the admin everywhere until they open it.
const visible = computed(() => props.onExample || Boolean(copy.value))
watch(visible, (now) => (shown.value = now), { immediate: true })

// Product events, counts and kinds only: how often the offer is seen, set aside or taken.
const offerKind = computed(() => (props.onBatch ? 'batch' : 'course'))
watch(
	() => props.onExample && !copy.value,
	(offered) => {
		if (offered)
			capture('make_it_mine_shown', {
				kind: offerKind.value,
				as_pill: collapsed.value,
				in_lesson: inLesson.value,
			})
	},
	{ immediate: true }
)
watch(connectStep, (asking) => {
	if (asking) capture('make_it_mine_connect_shown', { kind: offerKind.value })
})

const working = computed(
	() => Boolean(copy.value) && status.value !== 'Ready' && !error.value
)

// Ready while they were elsewhere: bring the panel back to say so.
watch(
	() => status.value,
	(now) => {
		if (now === 'Ready') expand()
	}
)

function forget() {
	if (timer) clearTimeout(timer)
	copy.value = null
	error.value = null
	status.value = 'Drafting'
	write(copyKey, null, local)
}

function openCopy() {
	const made = copy.value
	if (!made) return
	forget()
	router.push(
		made.batch
			? { name: 'BatchDetail', params: { batchName: made.batch } }
			: { name: 'CourseDetail', params: { courseName: made.course } }
	)
}

// A batch being made keeps saying so on every page; before that, the page on screen decides.
const isBatch = computed(() =>
	copy.value ? Boolean(copy.value.batch) : props.onBatch
)
const offer = computed(() =>
	isBatch.value ? __('Make this batch yours') : __('Make this course yours')
)

const heading = computed(() =>
	status.value === 'Ready' && copy.value
		? isBatch.value
			? __('Your batch is ready')
			: __('Your course is ready')
		: offer.value
)
const subheading = computed(() => {
	const same = isBatch.value
		? __('Same schedule and courses, your topic')
		: __('Same lessons, your topic')
	if (!copy.value || status.value === 'Ready') return same
	if (error.value) return __('Lumi could not finish it')
	return __('Lumi is writing it')
})
const pillLabel = computed(() => {
	if (status.value === 'Ready' && copy.value)
		return isBatch.value
			? __('Your batch is ready')
			: __('Your course is ready')
	if (working.value) return __('Lumi is writing your course')
	return offer.value
})
</script>
