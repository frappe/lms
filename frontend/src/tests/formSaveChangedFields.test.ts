/**
 * A record's form saves only what was changed in it. The batch form sent its whole copy, so a
 * batch published from the header went back to Draft on the form's next save.
 */
import { describe, expect, it } from 'vitest'
import { changedFields } from '@/utils/formSave'

const original = {
	name: 'batch-1',
	title: 'Spring batch',
	description: 'Old line',
	published: 0,
	courses: [{ course: 'a' }],
	modified: '2026-12-08 20:00:00',
}

describe('what a form saves', () => {
	it('leaves out a field another screen changed on the server', () => {
		// Published from the header after the form loaded: the form's copy still says draft.
		const doc = { ...original, published: false, description: 'New line' }
		expect(changedFields(doc, original, ['modified', 'courses'])).toEqual({
			description: 'New line',
		})
	})

	it('never sends a table another form owns, even when it differs', () => {
		const doc = { ...original, courses: [] }
		expect(changedFields(doc, original, ['modified', 'courses'])).toEqual({})
	})

	it('sends a field the form cleared', () => {
		expect(changedFields({ ...original, description: '' }, original)).toEqual({
			description: '',
		})
	})

	it('treats a missing value and null as the same', () => {
		expect(changedFields({ ...original, end_date: null }, original)).toEqual({})
	})
})
