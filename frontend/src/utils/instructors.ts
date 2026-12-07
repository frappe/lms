import type { CourseInstructorInfo } from '@/types'

// Instructors are matched on username: their `name` is a login email, sent only
// to the instructor themselves.
export const isInstructorOf = (
	instructors: CourseInstructorInfo[] | null | undefined,
	username: unknown
): boolean =>
	typeof username === 'string' &&
	username !== '' &&
	(instructors ?? []).some((instructor) => instructor.username === username)

/** The usernames the instructor pickers hold and the editors save. */
export const usernamesOf = (
	instructors: CourseInstructorInfo[] | null | undefined
): string[] =>
	(instructors ?? [])
		.map((instructor) => instructor.username)
		.filter(Boolean) as string[]
