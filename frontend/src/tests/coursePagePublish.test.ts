// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const page = readFileSync(
	join(__dirname, '..', 'pages', 'Courses', 'CoursePage.vue'),
	'utf8'
)

describe('CoursePage', () => {
	it('shows the AI course Publish button to Moderators only', () => {
		const button = page.match(/<Button\s[^>]*@click="publishAI"/)?.[0]
		expect(button).toContain('user.data?.is_moderator')
	})
})
