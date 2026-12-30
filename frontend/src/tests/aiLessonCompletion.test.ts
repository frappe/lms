import { describe, expect, it } from 'vitest'
import { completesByItsWork } from '@/utils/lessonKind'

describe('a lesson of a course built with AI', () => {
	it('completes through its work, never on the page timer', () => {
		for (const icon of [
			'icon-lumi',
			'icon-roleplay',
			'icon-scenario',
			'icon-check',
			'icon-finish',
		])
			expect(completesByItsWork(icon)).toBe(true)
	})

	it('leaves reading, video and other lessons on the timer', () => {
		for (const icon of ['icon-list', 'icon-youtube', 'icon-quiz', null])
			expect(completesByItsWork(icon)).toBe(false)
	})
})
