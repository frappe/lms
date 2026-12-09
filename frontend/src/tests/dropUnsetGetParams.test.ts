import { describe, expect, it } from 'vitest'
import { dropUnsetGetParams } from '@/utils/resource'

describe('dropUnsetGetParams', () => {
	it('leaves null and undefined out of a GET', () => {
		const options = dropUnsetGetParams({
			url: 'lms.x',
			method: 'GET',
			params: { course: 'c', student_view: null, chapter: undefined, n: 0 },
		})
		expect(options.params).toEqual({ course: 'c', n: 0 })
		expect(options.url).toBe('lms.x')
	})

	it('keeps a POST body as it is', () => {
		const options = { method: 'POST', params: { reason: null } }
		expect(dropUnsetGetParams(options)).toBe(options)
	})
})
