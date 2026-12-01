<template>
	<div class="w-full p-5 sm:py-8">
		<div v-if="!ai" class="h-64 animate-pulse rounded-7 bg-surface-gray-1" />
		<template v-else>
			<h1 class="text-3xl-semibold text-ink-gray-9">
				{{ course.data?.title }}
			</h1>
			<p
				v-if="ai.short_introduction && !drafting"
				class="mt-3 max-w-[680px] text-p-lg text-ink-gray-7"
			>
				{{ ai.short_introduction }}
			</p>

			<div
				class="mt-8 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-14"
			>
				<section>
					<div
						class="flex items-baseline justify-between gap-4 border-b border-outline-gray-1 pb-3"
					>
						<h2 class="text-lg-semibold text-ink-gray-9">
							{{ __('Lessons') }}
						</h2>
						<span
							v-if="planLessons.length && !drafting"
							class="text-p-base text-ink-gray-6"
						>
							{{ lessonCount }}
						</span>
					</div>

					<div v-if="drafting" class="py-6">
						<p class="flex items-center gap-2 text-p-base text-ink-gray-7">
							<LoadingIndicator class="size-3.5" />
							{{ __('Drafting your lessons. About a minute.') }}
						</p>
						<div class="mt-4 divide-y divide-outline-gray-1" aria-hidden="true">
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
					<p v-else-if="ai.draft_error" class="py-6 text-p-base text-ink-red-6">
						{{ ai.draft_error }}
					</p>
					<p
						v-else-if="!planLessons.length"
						class="py-6 text-p-base text-ink-gray-6"
					>
						{{
							__('Say what learners should be able to do, then draft the plan.')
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
								<span :class="iconOf(lesson)" class="size-4 text-ink-gray-7" />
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
									<Button
										v-if="lesson.kind !== 'finish'"
										variant="ghost"
										:label="__('Change')"
										@click="change(lesson)"
									>
										<template #prefix>
											<span class="lucide-pencil size-4 text-ink-gray-7" />
										</template>
									</Button>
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

				<aside class="space-y-10">
					<section>
						<div class="flex items-center justify-between gap-3">
							<h2 class="text-lg-semibold text-ink-gray-9">
								{{ __('Material') }}
							</h2>
							<FileUploader
								:fileTypes="MATERIAL_TYPES"
								:private="true"
								@success="(file: { file_url: string }) => materialList?.add(file.file_url)"
							>
								<template #default="{ openFileSelector, uploading }">
									<Button
										variant="subtle"
										:label="__('Add')"
										:loading="uploading"
										@click="openFileSelector"
									>
										<template #prefix>
											<span class="lucide-plus size-4" aria-hidden="true" />
										</template>
									</Button>
								</template>
							</FileUploader>
						</div>
						<p
							v-if="!ai.sources.length"
							class="mt-2 text-p-base text-ink-gray-6"
						>
							{{ __('Add a policy or guide for Lumi to teach from.') }}
						</p>
						<MaterialList
							ref="materialList"
							class="mt-2"
							:showAdd="false"
							:sources="ai.sources"
							:ensureCourse="() => Promise.resolve(ai!.name)"
							@changed="(sources) => (ai!.sources = sources)"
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
						/>
						<Button
							class="mt-3"
							:loading="rebuilding"
							:disabled="drafting || !goal.trim()"
							@click="rebuild"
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
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
	Button,
	call,
	FileUploader,
	FormControl,
	LoadingIndicator,
	toast,
} from 'frappe-ui'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import MaterialList from '@/components/Courses/MaterialList.vue'
import AILessonDialog from '@/components/Courses/AILessonDialog.vue'
import { MATERIAL_TYPES } from '@/utils/aiCourse'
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

// Each step about 45 characters a line in this column, so nothing is cut off.
const goalRows = computed(() =>
	Math.min(10, Math.max(3, Math.ceil(goal.value.length / 40)))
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
	return __('How it went, and what is left')
}

const materialList = ref<InstanceType<typeof MaterialList> | null>(null)

const load = async () => {
	ai.value = await call('lms.lms.ai.api.get_ai_course', {
		course: props.course.data?.name,
	})
	if (!goal.value) goal.value = ai.value?.ai_goal || ''
}

// While the plan is drafted, look again every three seconds; the page fills in when it lands.
let poll: ReturnType<typeof setTimeout> | null = null
watch(drafting, (now) => {
	if (now) watchDrafting()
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

const rebuild = async () => {
	rebuilding.value = true
	try {
		await call('lms.lms.ai.api.save_ai_course', {
			course: ai.value!.name,
			values: { ai_goal: goal.value },
		})
		await call('lms.lms.ai.api.draft_plan', { course: ai.value!.name })
		await load()
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		rebuilding.value = false
	}
}

const change = (lesson: Record<string, any>) => {
	editing.value = lesson
}

const onSaved = (next: Record<string, any>) => {
	ai.value = next
	editing.value = null
	props.course.reload()
}

onMounted(async () => {
	await load()
	if (drafting.value) watchDrafting()
})
onBeforeUnmount(() => {
	unmounted = true
	if (poll) clearTimeout(poll)
})
</script>
