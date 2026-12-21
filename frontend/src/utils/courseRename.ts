/**
 * A course made without a title is named after the placeholder, untitled-course-3, and takes a
 * name from its title when its plan lands. A page open on the old name opens afresh at the new
 * address: the page holds its course by name, so saves would still go to the old one.
 */
import type { Ref } from 'vue'

export const UNTITLED_COURSE = /^untitled-course(-\d+)?$/

/**
 * Sent before the page moves: a part of it with a save still waiting, such as text typed a moment
 * ago, hands over that save, and the page moves once it is done.
 */
export const BEFORE_COURSE_MOVE = 'lms:before-course-move'
export type BeforeCourseMove = CustomEvent<{ wait: (save: Promise<unknown>) => void }>

/** Sent when the plan starts drafting or material starts being read: a rename may follow. */
export const COURSE_BUSY = 'lms:course-busy'

/** Open the same page, with the same tab and query, for the course under its new name. */
export function openRenamedCourse(old: string, name: string): void {
	const { pathname, search, hash } = window.location
	const path = pathname.replace(
		`/courses/${encodeURIComponent(old)}`,
		`/courses/${encodeURIComponent(name)}`
	)
	window.location.replace(path + search + hash)
}

/**
 * Move a course page to the course's new name. Settings still being edited go with it: kept for
 * the new name and put back there as unsaved edits, since this copy of the form, from before the
 * plan landed, can neither be saved to the old name nor checked against the course as it is now.
 */
// More than one check can find the rename at once: the page moves, and saves what is pending, once.
let moving = false

export async function moveToRenamedCourse(
	old: string,
	name: string,
	form: { isDirty: Readonly<Ref<boolean>>; setAside: (name: string) => void }
): Promise<void> {
	if (moving) return
	moving = true
	try {
		const saves: Promise<unknown>[] = []
		window.dispatchEvent(
			new CustomEvent(BEFORE_COURSE_MOVE, {
				detail: { wait: (save: Promise<unknown>) => saves.push(save) },
			})
		)
		await Promise.allSettled(saves)
		if (form.isDirty.value) form.setAside(name)
		openRenamedCourse(old, name)
	} finally {
		moving = false
	}
}
