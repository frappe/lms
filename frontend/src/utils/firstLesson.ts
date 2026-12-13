import { toast } from 'frappe-ui'
import type { Router } from 'vue-router'
import {
	studentViewQuery,
	type StudentViewMode,
} from '@/composables/useStudentView'

/**
 * Says the learner is enrolled and, when the course has lessons, opens its first one at once.
 * There is no wait in between: for those seconds the course showed a Start Learning button
 * next to the news that the lesson was opening. Returns whether a lesson was opened.
 */
export function openFirstLesson(
	router: Router,
	course: { name?: string; lessons?: number } | null | undefined,
	mode: StudentViewMode | null = null
): boolean {
	toast.success(__('You are enrolled.'))
	if (!course?.name || !course.lessons) return false
	router.push({
		name: 'Lesson',
		params: { courseName: course.name, chapterNumber: 1, lessonNumber: 1 },
		query: studentViewQuery(mode),
	})
	return true
}
