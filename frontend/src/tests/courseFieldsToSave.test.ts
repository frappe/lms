/**
 * The Settings form saved its whole copy of the course. A copy loaded before a plan was drafted
 * has no chapters and the old title and status, and saving it wrote those back: the course lost
 * its chapters and the Plan tab showed no plan. The form now saves only what was changed in it.
 */
import { describe, expect, it } from 'vitest'
import { courseFieldsToSave, takeFromServer } from '@/utils/courseForm'

const loaded = {
	name: 'isms',
	title: 'Untitled course',
	ai_status: 'Draft',
	published: false,
	paid_course: false,
	chapters: [],
	people: [{ member: 'a@example.com', role: 'Editor' }],
	modified: '2026-12-08 20:00:00',
}

describe('what the course form saves', () => {
	it('sends only the fields changed in the form', () => {
		const doc = { ...loaded, published: 1, title: 'ISMS Refresher' }
		expect(courseFieldsToSave(doc, loaded)).toEqual({
			published: 1,
			title: 'ISMS Refresher',
		})
	})

	it('leaves what the server changed since alone', () => {
		// The plan was drafted after the form loaded: its copy still has the old status and no chapters.
		const fields = courseFieldsToSave({ ...loaded, paid_course: 1 }, loaded)
		expect(fields).toEqual({ paid_course: 1 })
		expect('chapters' in fields).toBe(false)
		expect('ai_status' in fields).toBe(false)
	})

	it('never sends the outline, even from a form with nothing to compare with', () => {
		const fields = courseFieldsToSave({ ...loaded, chapters: [] }, null)
		expect('chapters' in fields).toBe(false)
		expect('modified' in fields).toBe(false)
		expect(fields.title).toBe('Untitled course')
	})

	it('does not count a switch written as 1 or 0 as a change', () => {
		const doc = { ...loaded, published: 0, paid_course: 0 }
		expect(courseFieldsToSave(doc, loaded)).toEqual({})
	})

	it('sends a changed list of people whole', () => {
		const people = [
			{ member: 'a@example.com', role: 'Editor' },
			{ member: 'b@example.com', role: 'Grader' },
		]
		expect(courseFieldsToSave({ ...loaded, people }, loaded)).toEqual({ people })
	})
})

describe('what another tab saved', () => {
	it('shows in the form without counting as its change', () => {
		const resource = {
			doc: { ...loaded } as Record<string, unknown>,
			originalDoc: { ...loaded } as Record<string, unknown>,
		}
		takeFromServer(resource, { title: 'ISMS Refresher', published: 1 })
		expect(resource.doc.title).toBe('ISMS Refresher')
		expect(courseFieldsToSave(resource.doc, resource.originalDoc)).toEqual({})
	})

	it('keeps an edit made in the form as a change', () => {
		const resource = {
			doc: { ...loaded, paid_course: 1 } as Record<string, unknown>,
			originalDoc: { ...loaded } as Record<string, unknown>,
		}
		takeFromServer(resource, { title: 'ISMS Refresher' })
		expect(courseFieldsToSave(resource.doc, resource.originalDoc)).toEqual({
			paid_course: 1,
		})
	})

	it('does nothing for a form that has not loaded', () => {
		expect(() => takeFromServer(null, { title: 'x' })).not.toThrow()
		expect(() => takeFromServer({ doc: null }, { title: 'x' })).not.toThrow()
	})
})
