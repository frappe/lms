<template>
	<div class="flex flex-col h-full">
		<div
			v-if="!hideHeader || withProgress || collapsible"
			class="bg-surface-gray-1 px-5 py-5 border-b"
		>
			<div v-if="!hideHeader || collapsible" class="flex items-center gap-2">
				<Button
					v-if="collapsible"
					variant="ghost"
					size="sm"
					class="-mx-1.5 shrink-0"
					data-testid="hide-chapters"
					:label="__('Hide chapters')"
					:tooltip="__('Hide chapters')"
					@click="emit('hide')"
				>
					<template #icon>
						<span class="lucide-panel-right-close size-4 text-ink-gray-6" />
					</template>
				</Button>
				<router-link
					v-if="!hideHeader"
					:to="{
						name: 'CourseDetail',
						params: { courseName },
						query: previewQuery,
					}"
					class="min-w-0 truncate text-lg-semibold text-ink-gray-9 leading-snug hover:underline"
					data-testid="course-home"
				>
					{{ courseTitle }}
				</router-link>
			</div>
			<template v-if="withProgress">
				<div
					class="flex items-center gap-2 text-sm text-ink-gray-7"
					:class="{ 'mt-4': !hideHeader }"
				>
					<template v-if="aiCourse && passed">
						<CircleCheck class="size-4 stroke-1.5 text-ink-green-8" />
						<span class="font-medium text-ink-green-8">{{
							__('Course complete')
						}}</span>
					</template>
					<template v-else>
						<Cloud class="size-4 stroke-1.5" />
						<span>{{ __('{0}% completed').format(displayedProgress) }}</span>
					</template>
					<span
						v-if="aiCourse && stepsDue"
						class="ms-auto flex items-center gap-1.5 font-medium text-ink-amber-7"
						data-testid="end-steps-left"
					>
						<span
							class="size-2 rounded-full bg-surface-amber-7"
							aria-hidden="true"
						/>
						{{
							stepsDue === 1
								? __('1 step left')
								: __('{0} steps left').format(stepsDue)
						}}
					</span>
				</div>
				<div
					class="h-1 w-full rounded-full bg-surface-gray-2 overflow-hidden mt-2"
				>
					<div
						class="h-full bg-surface-gray-10 transition-all"
						:style="{ width: `${displayedProgress}%` }"
					/>
				</div>
			</template>
		</div>

		<ListSkeleton
			v-if="outlineLoading && !outline"
			icon
			:rows="8"
			class="flex-1 px-2 py-3"
		/>
		<div v-else class="flex-1 overflow-y-auto px-2 py-3">
			<ul class="list-none">
				<li v-for="chapter in outline || []" :key="chapter.name">
					<Disclosure
						v-slot="{ open }"
						:defaultOpen="chapterDefaultOpen(chapter)"
					>
						<DisclosureButton
							class="w-full flex items-center justify-between rounded-4 px-3 py-2 hover:bg-surface-gray-2 text-start"
						>
							<div
								class="flex items-center gap-2 text-base-medium leading-5 text-ink-gray-9 min-w-0"
							>
								<ChevronDown
									class="size-4 stroke-1.5 shrink-0 transition-transform"
									:class="{ '-rotate-90': !open }"
								/>
								<span class="truncate">{{ chapter.title }}</span>
							</div>
							<span
								v-if="chapter.lessons?.length"
								class="text-sm text-ink-gray-6 shrink-0"
							>
								{{ chapter.lessons.length }}
							</span>
						</DisclosureButton>
						<DisclosurePanel>
							<ul class="list-none">
								<li v-for="lesson in chapter.lessons || []" :key="lesson.name">
									<component
										:is="
											lesson.locked
												? 'div'
												: inlineSelect
												? 'button'
												: 'router-link'
										"
										:type="
											!lesson.locked && inlineSelect ? 'button' : undefined
										"
										:to="
											lesson.locked || inlineSelect
												? undefined
												: {
														name: 'Lesson',
														params: {
															courseName,
															chapterNumber: lesson.number.split('-')[0],
															lessonNumber: lesson.number.split('-')[1],
														},
														query: previewQuery,
												  }
										"
										v-prefetch="
											lesson.locked || inlineSelect
												? null
												: lessonQuery(
														courseName,
														...splitLessonNumber(lesson.number),
														studentView
												  )
										"
										class="flex w-full items-center gap-3 rounded-4 ps-9 pe-3 py-2 text-start text-sm leading-5 text-ink-gray-8 hover:bg-surface-gray-2"
										:class="[
											lesson.locked
												? 'cursor-not-allowed opacity-60'
												: inlineSelect
												? 'cursor-pointer'
												: '',
											isActive(lesson.number)
												? 'bg-surface-gray-2 text-ink-gray-9'
												: '',
										]"
										@click="onLessonClick(lesson)"
									>
										<component
											:is="iconFor(lesson.icon)"
											class="size-4 stroke-1.5 shrink-0 text-ink-gray-7"
										/>
										<span class="truncate flex-1">{{ lesson.title }}</span>
										<template v-if="lesson.locked">
											<Tooltip :text="lockReason">
												<LockKeyhole
													class="size-4 stroke-1.5 shrink-0 text-ink-gray-4"
													aria-hidden="true"
												/>
											</Tooltip>
											<span class="sr-only">{{ __('Locked') }}</span>
											<span class="sr-only">{{ lockReason }}</span>
										</template>
										<template v-else-if="withProgress && lesson.is_complete">
											<CircleCheck
												class="size-4 stroke-1.5 shrink-0 text-ink-green-8 fill-none"
												aria-hidden="true"
											/>
											<span class="sr-only">{{ __('Completed') }}</span>
										</template>
										<Circle
											v-else-if="withProgress"
											class="size-4 stroke-1.5 shrink-0 text-ink-gray-4"
										/>
									</component>
								</li>
							</ul>
						</DisclosurePanel>
					</Disclosure>
				</li>
			</ul>
			<CourseEndSteps
				v-if="aiCourse && withProgress"
				:courseName="courseName"
				:progress="displayedProgress"
			/>
		</div>
	</div>
</template>

<script setup>
import { computed, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { Button, Tooltip } from 'frappe-ui'
import { useFrappeQuery } from '@/data'
import { courseOutlineQuery } from '@/data/queries/courses'
import { lessonQuery, splitLessonNumber } from '@/data/queries/lessons'
import { vPrefetch } from '@/directives/prefetch'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import CourseEndSteps from '@/components/Courses/CourseEndSteps.vue'
import { useCourseEndSteps } from '@/composables/useCourseEndSteps'
import { completesByItsWork } from '@/utils/lessonKind'
import { studentViewMode, studentViewQuery } from '@/composables/useStudentView'
import { Disclosure, DisclosureButton, DisclosurePanel } from '@headlessui/vue'
import {
	ChevronDown,
	Circle,
	CircleCheck,
	Flag,
	MessagesSquare,
	Signpost,
	Sparkles,
	Cloud,
	FileText,
	HelpCircle,
	LockKeyhole,
	MonitorPlay,
	NotebookPen,
	SquareCode,
} from 'lucide-vue-next'

const props = defineProps({
	courseName: { type: String, required: true },
	courseTitle: { type: String, default: '' },
	progress: { type: Number, default: 0 },
	selectedLessonNumber: { type: String, default: '' },
	completedLesson: { type: String, default: null },
	inlineSelect: { type: Boolean, default: false },
	withProgress: { type: Boolean, default: true },
	hideHeader: { type: Boolean, default: false },
	// Shows a button that folds the panel away; the page owns the fold.
	collapsible: { type: Boolean, default: false },
})

const emit = defineEmits(['select-lesson', 'hide'])

// Keep ?studentView=1 across lesson hops, or a moderator previewing the course
// silently reverts to their own identity on the first sidebar click.
const route = useRoute()
const studentView = computed(() => studentViewMode(route.query.studentView))
const previewQuery = computed(() => studentViewQuery(studentView.value))

// Same params as the lesson page's outline, so both read one cache entry.
const outlineCall = useFrappeQuery(
	courseOutlineQuery(() => props.courseName, {
		progress: () => props.withProgress,
		studentView,
	})
)
const outline = computed(() => outlineCall.data.value?.message)
const outlineLoading = outlineCall.isValidating

// Re-runs whenever either source updates so a completion event that
// lands before outline.data finishes loading still gets applied (and a
// late-arriving outline reload doesn't wipe an already-marked lesson).
watchEffect(() => {
	const lessonName = props.completedLesson
	if (!lessonName || !outline.value) return
	for (const chapter of outline.value) {
		const found = chapter.lessons?.find((l) => l.name === lessonName)
		if (found) {
			found.is_complete = true
			return
		}
	}
})

// Lessons unlock in course order: one stays locked while any earlier lesson is
// incomplete (compute_locked_lessons).
const lockReason = __('Complete the previous lessons to unlock this one')

const displayedProgress = computed(() => Math.ceil(props.progress || 0))

// An AI course ends with steps under its lessons instead of a Finish lesson.
const aiCourse = computed(() =>
	(outline.value || []).some((chapter) =>
		chapter.lessons?.some((lesson) => completesByItsWork(lesson.icon))
	)
)
const { stepsDue, passed } = useCourseEndSteps(() => props.courseName)

function iconFor(icon) {
	switch (icon) {
		case 'icon-youtube':
			return MonitorPlay
		case 'icon-quiz':
			return HelpCircle
		case 'icon-assignment':
			return NotebookPen
		case 'icon-code':
			return SquareCode
		case 'icon-lock':
			return LockKeyhole
		case 'icon-lumi':
			return Sparkles
		case 'icon-roleplay':
			return MessagesSquare
		case 'icon-scenario':
			return Signpost
		case 'icon-check':
			return CircleCheck
		case 'icon-finish':
			return Flag
		default:
			return FileText
	}
}

function isActive(number) {
	return props.selectedLessonNumber === number
}

function onLessonClick(lesson) {
	if (lesson.locked) return
	emit('select-lesson', {
		chapterNumber: lesson.number.split('-')[0],
		lessonNumber: lesson.number.split('-')[1],
	})
}

function chapterDefaultOpen(chapter) {
	if (!props.selectedLessonNumber) return chapter.idx === 1
	return (
		chapter.lessons?.some((l) => l.number === props.selectedLessonNumber) ||
		false
	)
}
</script>
