import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useFrappeQuery } from '@/data'
import { courseOutlineQuery } from '@/data/queries/courses'
import { lessonQuery } from '@/data/queries/lessons'
import { useFlowChanges } from '@/composables/useFlowChanges'
import { studentViewMode } from '@/composables/useStudentView'
import type { LessonPayload, LessonProps, OutlineChapter } from './types'

/** Loads the lesson and the course outline it sits in, and reloads them on changes. */
export function useLessonPage(props: LessonProps) {
	const route = useRoute()
	// Moved by the page, not by the route, so the old editor is gone before the next lesson loads.
	const lessonAt = ref({
		chapter: props.chapterNumber as string | string[],
		lesson: props.lessonNumber as string | string[],
	})
	const studentView = computed(() => studentViewMode(route.query.studentView))
	const lessonCall = useFrappeQuery(
		lessonQuery(
			() => props.courseName,
			() => lessonAt.value.chapter,
			() => lessonAt.value.lesson,
			studentView
		)
	)
	const lessonData = computed(
		() => lessonCall.data.value?.message as LessonPayload
	)
	// Same params as StudentLessonSidebar's, so both read one cache entry.
	const outlineCall = useFrappeQuery(
		courseOutlineQuery(() => props.courseName, { progress: true, studentView })
	)
	const outlineData = computed(
		() => outlineCall.data.value?.message as OutlineChapter[] | undefined
	)
	const reloadOutline = () => outlineCall.mutate()

	// The server answers student view as a learner in that mode: enrolling or
	// resetting progress changes the locks and the lesson itself.
	const reloadAsStudent = (): void => {
		lessonCall.mutate()
		reloadOutline()
	}

	useFlowChanges({
		doctypes: ['Course Lesson'],
		name: () => lessonData.value?.name,
		reload: () => lessonCall.mutate(),
	})
	useFlowChanges({
		doctypes: ['LMS Course', 'Course Chapter', 'Course Lesson'],
		reload: reloadOutline,
	})

	return { lessonAt, lessonData, outlineData, reloadOutline, reloadAsStudent }
}
