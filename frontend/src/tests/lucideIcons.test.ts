import { describe, expect, it } from 'vitest'
import * as icons from '@/utils/lucideIcons'

describe('lucideIcons', () => {
	it.each(['Youtube', 'YoutubeIcon', 'LucideYoutube', 'Github', 'RailSymbol'])(
		'still resolves %s, which lucide 1.0 dropped',
		(name) => {
			expect((icons as Record<string, unknown>)[name]).toBeTypeOf('function')
		}
	)

	it('still resolves the icons lucide renamed', () => {
		expect(icons.HelpCircle).toBe(icons.CircleHelp)
		expect(icons.BookOpen).toBeTypeOf('function')
	})
})
