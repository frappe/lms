/**
 * When the plan renames an untitled course, the course page moves to the new address. Settings
 * still being edited go with it, kept for the new name: this copy of the form can neither be
 * saved to the old name nor checked against the course the plan has just changed.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

import { BEFORE_COURSE_MOVE, moveToRenamedCourse } from '@/utils/courseRename'

const realLocation = window.location
const replace = vi.fn()
afterEach(() => {
	Object.defineProperty(window, 'location', { value: realLocation, configurable: true })
	replace.mockReset()
})
const onPage = () =>
	Object.defineProperty(window, 'location', {
		configurable: true,
		value: { pathname: '/lms/courses/untitled-course-3', search: '', hash: '#settings', replace },
	})

describe('moving to a renamed course', () => {
	it('keeps unsaved settings for the new name, then opens the new address', async () => {
		onPage()
		const form = { isDirty: ref(true), setAside: vi.fn() }
		await moveToRenamedCourse('untitled-course-3', 'data-security', form)
		expect(form.setAside).toHaveBeenCalledWith('data-security')
		expect(replace).toHaveBeenCalledWith('/lms/courses/data-security#settings')
	})

	it('keeps nothing aside when nothing is being edited', async () => {
		onPage()
		const form = { isDirty: ref(false), setAside: vi.fn() }
		await moveToRenamedCourse('untitled-course-3', 'data-security', form)
		expect(form.setAside).not.toHaveBeenCalled()
		expect(replace).toHaveBeenCalledWith('/lms/courses/data-security#settings')
	})

	it('waits for a save still pending, such as text typed a moment ago', async () => {
		onPage()
		let finish!: () => void
		const pending = new Promise<void>((resolve) => (finish = resolve))
		const handOver = (event: Event) => (event as CustomEvent).detail.wait(pending)
		window.addEventListener(BEFORE_COURSE_MOVE, handOver)
		const moved = moveToRenamedCourse('untitled-course-3', 'data-security', {
			isDirty: ref(false),
			setAside: vi.fn(),
		})
		await Promise.resolve()
		expect(replace).not.toHaveBeenCalled()
		finish()
		await moved
		expect(replace).toHaveBeenCalledWith('/lms/courses/data-security#settings')
		window.removeEventListener(BEFORE_COURSE_MOVE, handOver)
	})

	it('moves once when two checks find the rename together', async () => {
		onPage()
		const before = vi.fn()
		window.addEventListener(BEFORE_COURSE_MOVE, before)
		const form = { isDirty: ref(false), setAside: vi.fn() }
		await Promise.all([
			moveToRenamedCourse('untitled-course-3', 'data-security', form),
			moveToRenamedCourse('untitled-course-3', 'data-security', form),
		])
		expect(before).toHaveBeenCalledTimes(1)
		expect(replace).toHaveBeenCalledTimes(1)
		window.removeEventListener(BEFORE_COURSE_MOVE, before)
	})
})
