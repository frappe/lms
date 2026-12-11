/**
 * A course made without a title is named after the placeholder, untitled-course-3, and takes a
 * name from its title when its plan lands. A page open on the old name opens afresh at the new
 * address: the page holds its course by name, so saves would still go to the old one.
 */
export const UNTITLED_COURSE = /^untitled-course(-\d+)?$/

/** Open the same page, with the same tab and query, for the course under its new name. */
export function openRenamedCourse(old: string, name: string): void {
	const { pathname, search, hash } = window.location
	const path = pathname.replace(
		`/courses/${encodeURIComponent(old)}`,
		`/courses/${encodeURIComponent(name)}`
	)
	window.location.replace(path + search + hash)
}
