import { toast } from 'frappe-ui'
import type { Router } from 'vue-router'
import {
	studentViewQuery,
	type StudentViewMode,
} from '@/composables/useStudentView'

/** Long enough to read the toast before the page changes. */
export const FIRST_LESSON_DELAY = 3000

/**
 * Says the learner is enrolled and, when the course has lessons, opens its first one
 * shortly after. Returns the timer, so a page that closes first can cancel the move.
 */
export function openFirstLessonSoon(
	router: Router,
	course: { name?: string; lessons?: number } | null | undefined,
	mode: StudentViewMode | null = null
): ReturnType<typeof setTimeout> | null {
	if (!course?.name || !course.lessons) {
		toast.success(__('You are enrolled.'))
		return null
	}
	toast.success(__('You are enrolled. Opening the first lesson.'))
	const courseName = course.name
	return setTimeout(() => {
		router.push({
			name: 'Lesson',
			params: { courseName, chapterNumber: 1, lessonNumber: 1 },
			query: studentViewQuery(mode),
		})
	}, FIRST_LESSON_DELAY)
}
