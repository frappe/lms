import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

// Vitest runs from frontend/.
const source = (path: string) => readFileSync(`src/${path}`, 'utf8')

// #2578 listed learner-visible strings that never reached `__()`.
describe('strings the learner journey shows', () => {
	it('keeps batch tab keys apart from their translated labels', () => {
		const page = source('pages/Batches/BatchDetail.vue')
		expect(page).toContain("key: 'overview'")
		expect(page).toContain("label: __('Overview')")
		expect(page).not.toContain('addToTabs(')
	})

	it.each([
		['components/DiscussionReplies.vue', "__('Type your reply here...')"],
		[
			'components/CommandPalette/CommandPalette.vue',
			':placeholder="__(\'Search\')"',
		],
		['components/Modals/EditCoverImage.vue', "__('search by keyword')"],
		['pages/Statistics.vue', ':subtitle="__(\'Signups per day\')"'],
		['components/Sidebar/UserDropdown.vue', "label: __('My Profile')"],
	])('%s translates %s', (path, call) => {
		expect(source(path)).toContain(call)
	})

	it('builds no plurals or labels from raw English', () => {
		expect(source('components/Quiz.vue')).not.toMatch(/\$\{\w+\} times/)
		expect(source('pages/Statistics.vue')).not.toMatch(/\s(sub)?title="[A-Z]/)
		expect(source('components/Sidebar/UserDropdown.vue')).not.toMatch(
			/label: '/
		)
		expect(source('pages/Billing.vue')).not.toContain(
			'Please login to access this page.'
		)
	})
})
