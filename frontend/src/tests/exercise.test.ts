import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import {
	collectOutputs,
	draftWriter,
	orderCasesForRun,
	restoredResults,
} from '@/pages/ProgrammingExercises/exerciseRunFlow'
import { runLiveCode } from '@/pages/ProgrammingExercises/liveCode'
import { useExerciseDraft } from '@/composables/useExerciseDraft'
import type { ConsoleLine } from '@/components/ProgrammingExercises/ExerciseConsole.vue'

// These tests cover a run; exercisePause.test.ts covers the pause.
vi.mock('@/pages/ProgrammingExercises/exerciseRunFlow', async (original) => ({
	...(await original<
		typeof import('@/pages/ProgrammingExercises/exerciseRunFlow')
	>()),
	RUNS_PAUSED: false,
}))

afterEach(() => vi.useRealTimers())

describe('a run', () => {
	const cases = [
		{ idx: 2, input: 'second input' },
		{ idx: 1, input: 'first input' },
	]
	const collect = (execute: (input: string) => Promise<string>) => {
		const lines: ConsoleLine[] = []
		return collectOutputs({
			cases: orderCasesForRun(cases),
			command: 'python solution.py',
			execute,
			onLine: (line) => lines.push(line),
		}).then((outcome) => ({ outcome, lines }))
	}

	it('runs cases in idx order, without reordering what it was given', () => {
		expect(orderCasesForRun(cases).map((c) => c.idx)).toEqual([1, 2])
		expect(cases.map((c) => c.idx)).toEqual([2, 1])
	})

	it('posts one output per case and never prints a hidden input', async () => {
		const { outcome, lines } = await collect(
			async (input) => input.split(' ')[0]
		)
		expect(outcome?.outputs).toEqual(['first', 'second'])
		expect(outcome?.elapsed).toHaveLength(2)
		expect(lines.map((line) => line.text).join('\n')).not.toContain('input')
	})

	it('abandons the run when a case throws, and says why', async () => {
		const { outcome, lines } = await collect(async (input) => {
			if (input === 'second input') throw new Error('runner unreachable')
			return 'ok'
		})
		expect(outcome).toBeNull()
		expect(lines.at(-1)).toEqual({
			text: 'runner unreachable',
			stream: 'stderr',
		})
	})

	it('fails at once when the runner closes mid-run, and not after it exits', async () => {
		const socket = new EventTarget()
		let onMessage: (msg: Record<string, string>) => void = () => {}
		vi.stubGlobal(
			'LiveCodeSession',
			vi.fn(function (options: { onMessage: typeof onMessage }) {
				onMessage = options.onMessage
				return { ws: socket }
			})
		)
		const run = () =>
			runLiveCode({
				baseUrl: 'https://runner.example',
				runtime: 'python',
				code: 'print(1)',
				stdin: '',
				onStderr: () => {},
			})

		const dropped = run()
		socket.dispatchEvent(new Event('close'))
		await expect(dropped).rejects.toThrow('closed the connection')

		const finished = run()
		onMessage({ msgtype: 'write', file: 'stdout', data: '1\n' })
		onMessage({ msgtype: 'exitstatus' })
		socket.dispatchEvent(new Event('close'))
		await expect(finished).resolves.toBe('1')
		delete (globalThis as { LiveCodeSession?: unknown }).LiveCodeSession
	})
})

describe('a restored submission', () => {
	const stored = [
		{
			idx: 1,
			input: 'add(2, 3)',
			output: '5',
			expected_output: '5',
			status: 'Passed',
		},
		{
			idx: 2,
			input: 'add(9, 9)',
			output: '18',
			expected_output: 'SECRET',
			status: 'Passed',
		},
	]
	const cases = [
		{ idx: 2, input: 'add(9, 9)', hidden: 1, expected_output: 'SECRET' },
		{ idx: 1, input: 'add(2, 3)', hidden: 0, expected_output: '5' },
	]

	it('keeps hidden cases and their answers hidden, matching on idx', () => {
		const restored = restoredResults(stored, cases)
		expect(restored.map((row) => [row.hidden, row.expected_output])).toEqual([
			[0, '5'],
			[1, null],
		])
	})

	it('hides every row until the exercise has loaded', () => {
		expect(restoredResults(stored, []).every((row) => row.hidden === 1)).toBe(
			true
		)
	})
})

describe('the code draft', () => {
	it('is kept per exercise and per learner', () => {
		useExerciseDraft(ref('two-sum'), ref('a@b.com')).save('mine')
		expect(localStorage.getItem('lms:pe-draft:two-sum:a@b.com')).toBe('mine')
		expect(useExerciseDraft(ref('two-sum'), ref('a@b.com')).draft.value).toBe(
			'mine'
		)
		expect(
			useExerciseDraft(ref('two-sum'), ref('c@d.com')).draft.value
		).toBeNull()
	})

	it('survives a storage that throws', () => {
		vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
			throw new Error('QuotaExceededError')
		})
		const draft = useExerciseDraft(ref('two-sum'), ref('a@b.com'))
		expect(() => draft.save('print(1)')).not.toThrow()
		expect(draft.saved.value).toBe(false)
	})

	// A pending autosave wrote one exercise's code under the next one.
	it.each([
		[0, true],
		[1, false],
	])(
		'saves a debounced write after %i exercise changes: %s',
		async (changes, saved) => {
			vi.useFakeTimers()
			const save = vi.fn()
			let generation = 0
			const write = useDebounceFn(
				draftWriter(save, () => generation),
				800
			)
			write(generation, 'code')
			generation += changes
			await vi.advanceTimersByTimeAsync(1000)
			expect(save).toHaveBeenCalledTimes(saved ? 1 : 0)
		}
	)
})
