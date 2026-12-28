import { describe, expect, it, vi } from 'vitest'
import { RUNS_PAUSED } from '@/pages/ProgrammingExercises/exerciseRunFlow'
import {
	loadLiveCode,
	runLiveCode,
} from '@/pages/ProgrammingExercises/liveCode'

describe('paused runs', () => {
	it('is on', () => {
		expect(RUNS_PAUSED).toBe(true)
	})

	it('does not load the runner script', async () => {
		const before = document.head.querySelectorAll('script').length
		await expect(
			loadLiveCode('https://runner.example/static/livecode.js')
		).rejects.toThrow()
		expect(document.head.querySelectorAll('script').length).toBe(before)
	})

	it('does not open a run', async () => {
		const session = vi.fn()
		vi.stubGlobal('LiveCodeSession', session)
		await expect(
			runLiveCode({
				baseUrl: 'https://runner.example',
				runtime: 'python',
				code: 'print(1)',
				stdin: '',
				onStderr: () => {},
			})
		).rejects.toThrow()
		expect(session).not.toHaveBeenCalled()
		vi.unstubAllGlobals()
	})
})
