<template>
	<SkeletonLoader v-if="!course.data" variant="course-page" />
	<div v-else class="p-5">
		<div
			class="flex flex-col @2xl:flex-row items-start justify-between w-full gap-x-8 gap-y-8"
		>
			<div class="w-full min-w-0 space-y-10 @2xl:w-2/3">
				<CourseHeading :course="course.data" :editable="editable" />
				<div class="@2xl:hidden">
					<CourseEditCard v-if="editable" :course="course" />
					<CourseCardOverlay
						v-else
						:course="course"
						:preview="preview"
						@enroll="(done) => emit('enroll', done)"
					/>
				</div>

				<section>
					<div class="flex items-baseline justify-between gap-4 mb-4">
						<h2 class="text-3xl-semibold text-ink-gray-9">
							{{ __('Course content') }}
						</h2>
						<div class="text-base text-ink-gray-6">
							{{ outlineStats }}
						</div>
					</div>
					<DraftCourseOutline
						v-if="form?.draftChapters"
						v-model="form.draftChapters.value"
					/>
					<div v-else class="border rounded-5 p-2">
						<ListSkeleton
							v-if="outlineCall.isValidating && !outline"
							icon
							:rows="10"
							class="p-3"
						/>
						<div
							v-else-if="!hasCourseContent"
							class="flex items-center justify-center px-4 py-10 text-center"
						>
							<span class="text-sm text-ink-gray-6">
								{{ __('Course content coming soon!') }}
							</span>
						</div>
						<CourseOutline
							v-else
							:courseName="course.data.name"
							:getProgress="Boolean(membership)"
							:editorLinks="isCourseAdmin && !preview"
							:skeletonRows="outlineRows"
						/>
					</div>
				</section>

				<AboutSection
					:title="__('About this course')"
					:editable="editable"
					:modelValue="
						editable ? form?.resource.doc?.description : course.data.description
					"
					:placeholder="
						__(
							'Describe what the course covers, who it is for and what learners can do at the end.'
						)
					"
					:missing="form?.isMissing?.('description')"
					@update:modelValue="setDescription"
				/>

				<CourseReviews
					v-if="course.data.name"
					:courseName="course.data.name"
					:membership="membership"
				/>
			</div>

			<aside
				class="hidden @2xl:flex w-[22rem] shrink-0 flex-col space-y-6 self-start sticky-below-header"
			>
				<CourseEditCard v-if="editable" :course="course" />
				<CourseCardOverlay
					v-else
					:course="course"
					:preview="preview"
					@enroll="(done) => emit('enroll', done)"
				/>
			</aside>
		</div>

		<RelatedCoursesEditor
			v-if="editable && form"
			v-model="form.relatedCourses.value"
			:courseName="course.data.name"
			:category="course.data.category"
			class="mt-12"
			@update:modelValue="form.markDirty()"
		/>
		<RelatedCourses v-else :courseName="course.data.name" class="mt-12" />
	</div>
</template>

<script setup lang="ts">
import { injectCourseForm } from '@/composables/useRecordForm'
import { chaptersToCreate } from '@/composables/useCourseDraft'
import { computed, inject, reactive } from 'vue'
import { useFrappeQuery } from '@/data'
import { courseOutlineQuery } from '@/data/queries/courses'
import type { CourseRecord, OutlineChapter, SessionUser } from '@/types'
import CourseCardOverlay from '@/components/CourseCardOverlay.vue'
import CourseOutline from '@/components/CourseOutline.vue'
import SkeletonLoader from '@/components/SkeletonLoader.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import CourseReviews from '@/components/CourseReviews.vue'
import RelatedCourses from '@/components/RelatedCourses.vue'
import RelatedCoursesEditor from '@/components/Courses/RelatedCoursesEditor.vue'
import CourseEditCard from '@/components/Courses/CourseEditCard.vue'
import CourseHeading from '@/components/Courses/CourseHeading.vue'
import DraftCourseOutline from '@/components/Courses/DraftCourseOutline.vue'
import AboutSection from '@/components/InlineEdit/AboutSection.vue'
import { isInstructorOf } from '@/utils/instructors'
import { useCourseFlowChanges } from '@/composables/useFlowChanges'

/** The course page. Instructors edit it in place; learners and previews read it. */
const props = defineProps<{
	course: CourseRecord
	preview?: 'not-enrolled' | 'enrolled' | null
}>()

const emit = defineEmits<{ enroll: [done: () => void] }>()

const user = inject<SessionUser>('$user')
const form = injectCourseForm()
useCourseFlowChanges(props.course)

const editable = computed<boolean>(
	() => !props.preview && Boolean(form?.resource.doc)
)

// In student view the server already answers as a learner in that mode.
const membership = computed(() => props.course.data?.membership || null)

const isCourseAdmin = computed<boolean>(
	() =>
		Boolean(user?.data?.is_moderator) ||
		isInstructorOf(props.course.data?.instructors, user?.data?.username)
)

function setDescription(value: string): void {
	if (!form?.resource.doc) return
	form.resource.doc.description = value
	form.markDirty()
}

// The outline the page's CourseOutline shows, so both read one entry.
const outlineCall = reactive(
	useFrappeQuery(
		courseOutlineQuery(() => props.course.data?.name, {
			progress: () => Boolean(membership.value),
			studentView: () => props.preview,
		})
	)
)
const outline = computed(
	() => outlineCall.data?.message as OutlineChapter[] | undefined
)

// A new course counts the rows it will create, not blank placeholders; a saved
// one, its own outline.
const outlineCounts = computed<{ chapters: number; lessons: number }>(() => {
	const draft = form?.draftChapters?.value
	const chapters = draft ? chaptersToCreate(draft) : outline.value ?? []
	const lessons = chapters.reduce(
		(acc: number, chapter: { lessons?: unknown[] }) =>
			acc + (chapter.lessons?.length || 0),
		0
	)
	return { chapters: chapters.length, lessons }
})

const outlineStats = computed(() => {
	const { chapters, lessons } = outlineCounts.value
	const parts: string[] = []
	if (chapters) {
		parts.push(
			chapters === 1 ? __('1 chapter') : __('{0} chapters').format(chapters)
		)
	}
	if (lessons) {
		parts.push(
			lessons === 1 ? __('1 lesson') : __('{0} lessons').format(lessons)
		)
	}
	return parts.join(' · ')
})

// The outline opens with its first chapter expanded.
const outlineRows = computed<number>(
	() =>
		(outline.value?.length || 0) + (outline.value?.[0]?.lessons?.length || 0)
)

const hasCourseContent = computed(() => {
	const chapters = outline.value || []
	const lessonCount = chapters.reduce(
		(acc, c) => acc + (c.lessons?.length || 0),
		0
	)
	return chapters.length > 0 && lessonCount > 0
})
</script>
