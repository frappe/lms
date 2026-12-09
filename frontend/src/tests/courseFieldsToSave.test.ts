/**
 * The Settings form saves its whole copy of the course. A copy loaded before a plan was drafted
 * has no chapters, and saving it took the drafted chapters off the course: the Plan tab then
 * showed no plan.
 */
import { describe, expect, it } from 'vitest'
import { courseFieldsToSave } from '@/utils/courseForm'

describe('what the course form saves', () => {
	it('leaves the outline out, so a stale copy cannot remove chapters', () => {
		const fields = courseFieldsToSave({
			name: 'isms',
			title: 'ISMS Refresher',
			published: 1,
			chapters: [],
			modified: '2026-12-08 20:00:00',
		})
		expect(fields).toEqual({ name: 'isms', title: 'ISMS Refresher', published: 1 })
		expect('chapters' in fields).toBe(false)
	})

	it('saves nothing for a form that has not loaded', () => {
		expect(courseFieldsToSave(null)).toEqual({})
	})
})
