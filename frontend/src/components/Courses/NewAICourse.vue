<template>
	<div>
		<section class="mt-10">
			<div class="flex items-center justify-between gap-3">
				<h2 class="text-base-semibold text-ink-gray-9">
					{{ __('Material') }}
				</h2>
				<AddMaterialMenu
					ref="materialMenu"
					:ensureCourse="ensureCourse"
					@changed="onSources"
				/>
			</div>
			<p v-if="!sources.length" class="mt-2 text-p-base text-ink-gray-6">
				{{ __('Add a file, a web page or a course to teach from.') }}
			</p>
			<MaterialList
				class="mt-2"
				:sources="sources"
				:ensureCourse="ensureCourse"
				:files="files"
				:showAdd="false"
				@changed="onSources"
			/>
		</section>

		<section class="mt-10">
			<h2 class="text-base-semibold text-ink-gray-9">
				{{ __('What should learners be able to do?') }}
			</h2>

			<template v-if="writing">
				<FormControl
					v-model="goal"
					type="textarea"
					variant="subtle"
					class="mt-3 [&_textarea]:!resize-none [&_textarea]:!px-4 [&_textarea]:!py-3 [&_textarea]:!text-p-base"
					:rows="rows"
					:aria-label="__('What should learners be able to do?')"
					:placeholder="
						__(
							'For example: everyone leaves the building calmly when the fire alarm sounds'
						)
					"
				/>
				<div class="mt-3 flex items-center justify-between gap-4">
					<span v-if="sources.length" class="text-p-sm text-ink-gray-6">
						{{ __('Need a starting point?') }}
						<button
							type="button"
							class="font-medium text-ink-gray-8 underline decoration-[var(--outline-gray-3)] underline-offset-2 hover:text-ink-gray-9 disabled:cursor-not-allowed disabled:opacity-50"
							:disabled="reading"
							@click="suggestFromMaterial"
						>
							{{ __('Suggest from my material') }}
						</button>
					</span>
					<span v-else class="text-p-sm text-ink-gray-6">
						{{ __('Say who it is for, and what good looks like') }}
					</span>
					<Button
						variant="solid"
						:disabled="!goal.trim() || reading"
						:loading="drafting"
						@click="draftPlan"
					>
						<template #prefix><span class="lucide-sparkles size-4" /></template>
						{{ __('Draft the plan') }}
					</Button>
				</div>
				<p v-if="reading" class="mt-2 text-p-sm text-ink-gray-6">
					{{ __('Drafting starts once your material is read.') }}
				</p>
			</template>

			<template v-else-if="reading || suggesting">
				<p class="mt-1 flex items-center gap-2 text-p-base text-ink-gray-6">
					<LoadingIndicator class="size-3.5" />
					{{ __('Reading your material. About twenty seconds.') }}
				</p>
				<div class="mt-6 divide-y divide-outline-gray-1" aria-hidden="true">
					<div v-for="n in 3" :key="n" class="space-y-2 py-4">
						<div
							class="h-3 animate-pulse rounded bg-surface-gray-2"
							:style="{ width: ['78%', '64%', '71%'][n - 1] }"
						/>
						<div
							class="h-2 animate-pulse rounded bg-surface-gray-1"
							:style="{ width: ['34%', '28%', '40%'][n - 1] }"
						/>
					</div>
				</div>
			</template>

			<template v-else>
				<p class="mt-1 text-p-base text-ink-gray-6">
					{{
						options.length
							? __('Drafted from your material')
							: suggestError || __('Write it in your own words.')
					}}
				</p>
				<div class="mt-3 divide-y divide-outline-gray-1">
					<button
						v-for="option in options"
						:key="option.label"
						type="button"
						class="-mx-3 flex w-[calc(100%+1.5rem)] items-center gap-4 rounded-7 px-3 py-3.5 text-start hover:bg-surface-gray-2"
						@click="pick(option.outcome)"
					>
						<span class="min-w-0 flex-1">
							<span class="block truncate text-p-base text-ink-gray-9">{{
								option.label
							}}</span>
							<span class="mt-1 block truncate text-p-sm text-ink-gray-6">{{
								option.outcome
							}}</span>
						</span>
						<span
							class="lucide-arrow-right size-4 shrink-0 text-ink-gray-5 rtl:rotate-180"
							aria-hidden="true"
						/>
					</button>
					<button
						type="button"
						class="-mx-3 flex w-[calc(100%+1.5rem)] items-center gap-4 rounded-7 px-3 py-3.5 text-start hover:bg-surface-gray-2"
						@click="writing = true"
					>
						<span class="flex-1 text-p-base text-ink-gray-6">{{
							__('Write your own')
						}}</span>
						<span
							class="lucide-arrow-right size-4 shrink-0 text-ink-gray-5 rtl:rotate-180"
							aria-hidden="true"
						/>
					</button>
				</div>
			</template>
		</section>
	</div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Button, call, FormControl, LoadingIndicator, toast } from 'frappe-ui'
import AddMaterialMenu from '@/components/Courses/AddMaterialMenu.vue'
import MaterialList from '@/components/Courses/MaterialList.vue'
import { isReading, type MaterialSource } from '@/utils/aiCourse'

interface Option {
	label: string
	outcome: string
}

const props = defineProps<{
	course: string | null
	pendingFile: string | null
}>()
const title = defineModel<string>('title', { default: '' })
const emit = defineEmits<{ created: [name: string] }>()
const router = useRouter()

const name = ref<string | null>(props.course)
const sources = ref<MaterialSource[]>([])
const goal = ref('')
const writing = ref(false)
const drafting = ref(false)
const suggesting = ref(false)
const options = ref<Option[]>([])
const suggestError = ref('')
const materialMenu = ref<InstanceType<typeof AddMaterialMenu> | null>(null)
const files = ref<Record<string, string>>({})

const reading = computed(() => isReading(sources.value))
const rows = computed(() =>
	Math.min(10, Math.max(3, Math.ceil(goal.value.length / 80) + 1))
)

// The course is made on the first thing that needs it: a file, or Draft the plan.
let creating: Promise<string> | null = null
const ensureCourse = (): Promise<string> => {
	if (name.value) return Promise.resolve(name.value)
	creating ||= call('lms.lms.ai.api.create_ai_course', {
		title: title.value.trim() || null,
	}).then(
		(created: string) => {
			name.value = created
			emit('created', created)
			return created
		},
		(err: unknown) => {
			// The next file or Draft tries again instead of repeating this failure.
			creating = null
			throw err
		}
	)
	return creating
}

const load = async () => {
	if (!name.value) return
	const course = await call('lms.lms.ai.api.get_ai_course', {
		course: name.value,
	})
	sources.value = course.sources
	files.value = course.files || {}
	if (!title.value && course.title !== 'Untitled course')
		title.value = course.title
	if (course.ai_goal && !goal.value) {
		goal.value = course.ai_goal
		writing.value = true
	}
}

const onSources = (next: MaterialSource[]) => {
	const first = !sources.value.length && next.length > 0
	sources.value = next
	options.value = []
	if (!next.length && !writing.value) writing.value = true
	// The first material with nothing typed yet: offer goals from it once it is read.
	else if (first && writing.value && !goal.value.trim()) suggestFromMaterial()
}

// While the material is read, look again every two seconds.
let poll: ReturnType<typeof setTimeout> | null = null
let unmounted = false
watch(reading, (now) => {
	if (now) watchReading()
	else maybeSuggest()
})
const watchReading = () => {
	if (poll) clearTimeout(poll)
	poll = setTimeout(async () => {
		await load().catch(() => null)
		if (!unmounted && reading.value) watchReading()
	}, 2000)
}

// Once the material is read, the AI offers a few goals to start from.
const maybeSuggest = async () => {
	if (writing.value || reading.value || !sources.value.length) return
	if (options.value.length || suggesting.value) return
	suggesting.value = true
	suggestError.value = ''
	try {
		const session = await call('lms.lms.ai.api.suggest_outcome', {
			course: await ensureCourse(),
		})
		let state = { running: true, options: [] as Option[], error: '' }
		while (state.running && !unmounted) {
			await new Promise((resolve) => setTimeout(resolve, 1500))
			state = await call('lms.lms.ai.api.outcome_state', { session })
		}
		options.value = state.options
		suggestError.value = state.error
	} catch (err) {
		suggestError.value = (err as Error).message
	} finally {
		suggesting.value = false
	}
}

// Asked for after typing: what they wrote stays, for "Write your own" to bring back.
const suggestFromMaterial = () => {
	writing.value = false
	maybeSuggest()
}

const pick = (outcome: string) => {
	goal.value = outcome
	writing.value = true
}

const draftPlan = async () => {
	drafting.value = true
	try {
		const course = await ensureCourse()
		await call('lms.lms.ai.api.save_ai_course', {
			course,
			values: { title: title.value, ai_goal: goal.value },
		})
		await call('lms.lms.ai.api.draft_plan', { course })
		router.push({
			name: 'CourseDetail',
			params: { courseName: course },
			hash: '#plan',
		})
	} catch (err) {
		toast.error((err as Error).message)
		drafting.value = false
	}
}

// A title typed after the course exists is kept with it.
let titleTimer: ReturnType<typeof setTimeout> | null = null
watch(title, (value) => {
	if (!name.value || !value.trim()) return
	if (titleTimer) clearTimeout(titleTimer)
	titleTimer = setTimeout(
		() =>
			call('lms.lms.ai.api.save_ai_course', {
				course: name.value,
				values: { title: value },
			}).catch(() => null),
		800
	)
})

onMounted(async () => {
	if (props.pendingFile) await materialMenu.value?.addFile(props.pendingFile)
	else if (name.value) await load()
	if (!props.pendingFile && !name.value) writing.value = true
	if (reading.value) watchReading()
	else maybeSuggest()
})
onBeforeUnmount(() => {
	unmounted = true
	if (poll) clearTimeout(poll)
	if (titleTimer) clearTimeout(titleTimer)
})
</script>
