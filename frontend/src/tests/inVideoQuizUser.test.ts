import { describe, expect, it, vi } from 'vitest'
import { inject, type App } from 'vue'

vi.hoisted(() => {
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {},
	})) as unknown as typeof window.matchMedia
})
vi.mock('@/utils/pdfViewer', () => ({ usesWebkitPdfViewer: () => false }))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: {} } }),
}))
// A name the resource really answers with, so a missing provide reads as
// undefined instead of as a user object that happens to be empty.
vi.mock('@/stores/user', () => ({
	usersStore: () => ({
		userResource: { data: { name: 'learner@example.com' } },
	}),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ user: null }) }))
// The translation plugin loads strings from the server; the test only needs __.
vi.stubGlobal(
	'fetch',
	vi.fn(async () => new Response('{"message": {}}')),
)

import { Upload } from '@/utils/upload'

// The editor mounts the video block as its own Vue app, so a component test that
// provides $user itself cannot see whether the app does. Quiz.vue does
// inject('$user')! and reads user.data.name for its answer storage key, so an
// app without the provide threw on Check and Submit (#3454).
describe('an in-video quiz in the lesson editor', () => {
	it('mounts the video block with the session user its quizzes read', async () => {
		const tool = new Upload({
			data: {
				file_url: '/files/lesson.mp4',
				file_type: 'mp4',
				quizzes: [{ quiz: 'quiz-a', time: 31 }],
			},
			readOnly: true,
		})

		const block = tool.render()
		// VideoBlock wires its metadata and timeupdate handlers in a 0 ms timer;
		// let it run before the app goes away.
		await new Promise((resolve) => setTimeout(resolve, 0))

		expect(block.querySelector('video')).not.toBeNull()
		// Vue keeps the app on the element it mounts to; Upload does not here.
		const app = (block as HTMLElement & { __vue_app__: App }).__vue_app__
		// Resolved the way a component inside that app resolves it.
		const user = app.runWithContext(() => inject('$user'))
		expect(user).toEqual({ data: { name: 'learner@example.com' } })
		app.unmount()
	})
})
