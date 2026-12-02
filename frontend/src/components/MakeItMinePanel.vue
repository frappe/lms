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
		:aria-label="__('Make this course yours')"
		class="fixed z-[1] rounded-[14px] border bg-surface-base text-base text-ink-gray-9 shadow-xl"
		:class="[corner, isMobile ? 'start-3' : 'w-[360px]']"
	>
		<div class="flex items-start gap-3 px-4 pt-4">
			<CharacterAvatar
				who="lumi"
				:mood="working ? 'think' : 'happy'"
				class="size-9 shrink-0"
			/>
			<div class="flex min-w-0 flex-1 flex-col gap-1">
				<div class="font-semibold">{{ heading }}</div>
				<div class="text-p-sm text-ink-gray-6">{{ subheading }}</div>
			</div>
			<Button variant="ghost" :aria-label="__('Hide')" @click="collapse">
				<template #icon>
					<span class="lucide-x size-4" aria-hidden="true" />
				</template>
			</Button>
		</div>

		<form v-if="!copy" class="flex flex-col" @submit.prevent="start">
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
			<div class="flex flex-wrap gap-1.5 px-4 pt-3">
				<span
					v-for="kind in kinds"
					:key="kind.label"
					class="flex items-center gap-1 rounded-full bg-surface-gray-2 px-2 py-0.5 text-xs text-ink-gray-7"
				>
					<span :class="kind.icon" class="size-3" aria-hidden="true" />
					{{ kind.label }}
				</span>
			</div>
			<div
				class="mt-4 flex items-center justify-between gap-3 border-t px-4 py-3"
			>
				<FileUploader
					:fileTypes="MATERIAL_TYPES"
					:private="true"
					@success="(file: { file_url: string; file_name: string }) => (document = file)"
				>
					<template #default="{ openFileSelector, uploading }">
						<button
							v-if="document"
							type="button"
							class="flex min-w-0 items-center gap-1.5 text-p-sm text-ink-gray-8"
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
					:label="__('Make it mine')"
					:disabled="!goal.trim()"
					:loading="starting"
				/>
			</div>
		</form>

		<div v-else class="flex flex-col gap-3 px-4 pb-4 pt-4">
			<div
				class="rounded-7 bg-surface-gray-2 px-3 py-2 text-p-sm text-ink-gray-8"
			>
				{{ copy.goal }}
			</div>
			<template v-if="status === 'Ready'">
				<Button
					variant="solid"
					:label="__('Open your course')"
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
import { Button, call, FileUploader, Textarea, toast } from 'frappe-ui'
import { useTelemetry } from '@framework/ui/telemetry/index'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import { useScreenSize } from '@/utils/composables'
import { MATERIAL_TYPES } from '@/utils/aiCourse'
import { helpOpen } from '@/utils/help'

/** On the example course, its lessons and the example batch: one sentence turns the example into
 * the admin's own course, drafted by Lumi in the background while they keep exploring. */
const props = defineProps<{
	user: string
	/** The page on screen is the example course, one of its lessons, or the example batch, and the
	 * admin has no course of their own yet. */
	onExample: boolean
}>()
// Whether the panel is on screen, so the other panel for that corner can make way.
const shown = defineModel<boolean>('shown', { default: false })

const route = useRoute()
const router = useRouter()
const { isMobile } = useScreenSize()
const { capture } = useTelemetry()

const kinds = [
	{ icon: 'lucide-sparkles', label: __('Lumi') },
	{ icon: 'lucide-git-branch', label: __('Scenario') },
	{ icon: 'lucide-users-round', label: __('Role-play') },
	{ icon: 'lucide-circle-check', label: __('Quiz') },
]

// The course being made outlives the page: it is kept per user, so a reload or another tab
// picks up the same draft.
type Copy = { course: string; goal: string }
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

async function start() {
	if (!goal.value.trim() || starting.value) return
	starting.value = true
	try {
		const course = await call('lms.lms.ai.api.make_example_mine', {
			goal: goal.value.trim(),
			file_url: document.value?.file_url,
		})
		copy.value = { course, goal: goal.value.trim() }
		write(copyKey, copy.value, local)
		capture('example_made_mine', { with_document: Boolean(document.value) })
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
		const state = await call('lms.lms.ai.api.example_copy_state', {
			course: copy.value.course,
		})
		status.value = state.status
		error.value = state.error || null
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
	const course = copy.value?.course
	if (!course) return
	forget()
	router.push({ name: 'CourseDetail', params: { courseName: course } })
}

const heading = computed(() =>
	status.value === 'Ready' && copy.value
		? __('Your course is ready')
		: __('Make this course yours')
)
const subheading = computed(() => {
	if (!copy.value) return __('Same lessons, your topic')
	if (status.value === 'Ready') return __('Same lessons, your topic')
	if (error.value) return __('Lumi could not finish it')
	return __('Lumi is writing it')
})
const pillLabel = computed(() => {
	if (status.value === 'Ready' && copy.value) return __('Your course is ready')
	if (working.value) return __('Lumi is writing your course')
	return __('Make this course yours')
})
</script>
