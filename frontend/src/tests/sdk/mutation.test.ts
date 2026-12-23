import { describe, expect, it, vi } from 'vitest'
import {
	useFrappeGetCall,
	useFrappeMutation,
	useFrappeUpdateDoc,
} from '@/data/sdk'
import { setup, waitFor } from './helpers'

const failure = { status: 417, data: { exc_type: 'ValidationError' } }

function deferred() {
	let resolve!: () => void
	const promise = new Promise<void>((r) => (resolve = r))
	return { promise, resolve }
}

describe('useFrappeMutation', () => {
	it('a validation message reaches onError and sends nothing', async () => {
		const onError = vi.fn()
		const { result, requests } = setup(() =>
			useFrappeMutation<unknown, { title: string }>({
				method: 'm.save',
				validate: (vars) => (vars.title ? undefined : 'Title is required'),
				onError,
			}),
		)
		expect(await result.run({ title: '' })).toBeUndefined()
		expect(onError).toHaveBeenCalledWith('Title is required', { title: '' })
		expect(requests).toHaveLength(0)
	})

	it('a request error goes to onError and run resolves undefined', async () => {
		const onError = vi.fn()
		const { result } = setup(
			() => useFrappeMutation({ method: 'm.save', onError }),
			() => failure,
		)
		expect(await result.run(undefined)).toBeUndefined()
		expect(onError.mock.calls[0]![0]).toMatchObject({ httpStatus: 417 })
		expect(result.error.value).toMatchObject({ httpStatus: 417 })
	})

	it('without onError a request error goes to frappe.onError', async () => {
		const onError = vi.fn()
		const { result } = setup(
			() => useFrappeMutation({ method: 'm.save' }),
			() => failure,
			{ onError },
		)
		await result.run()
		expect(onError.mock.calls[0]![0]).toMatchObject({ httpStatus: 417 })
	})

	it('per-call handlers run after the hook ones', async () => {
		const calls: string[] = []
		const { result } = setup(
			() =>
				useFrappeMutation({
					method: 'm.save',
					onError: () => calls.push('hook'),
				}),
			() => failure,
		)
		await result.run(undefined, { onError: () => calls.push('call') })
		expect(calls).toEqual(['hook', 'call'])
	})

	it('a bug in onSuccess is rethrown', async () => {
		const { result } = setup(() =>
			useFrappeMutation({
				method: 'm.save',
				onSuccess: () => {
					throw new TypeError('bug')
				},
			}),
		)
		await expect(result.run()).rejects.toThrow('bug')
	})

	it('rethrows a failure that is not a request', async () => {
		const boom = new Error('before sending')
		const { result } = setup(() =>
			useFrappeMutation({ run: () => Promise.reject(boom) }),
		)
		await expect(result.run()).rejects.toBe(boom)
	})

	it('refreshes invalidates the given prefixes', async () => {
		let version = 1
		const { result, requests } = setup(
			() => ({
				read: useFrappeGetCall('m.read'),
				save: useFrappeMutation({ method: 'm.save', refreshes: [['m.read']] }),
			}),
			(req) => ({
				data: { message: req.url.endsWith('m.read') ? version : 'ok' },
			}),
		)
		await waitFor(() => result.read.data.value?.message === 1)
		version = 2
		expect(await result.save.run()).toEqual({ message: 'ok' })
		await waitFor(() => result.read.data.value?.message === 2)
		expect(requests).toHaveLength(3)
	})

	it('optimistic shows the change at once and rolls back on error', async () => {
		const gate = deferred()
		const { result, frappe } = setup(
			() =>
				useFrappeMutation<unknown, number>({
					method: 'm.save',
					optimistic: { key: ['count'], update: (old, add) => old + add },
				}),
			async () => {
				await gate.promise
				return failure
			},
		)
		frappe.cache.setData(['count'], 1)
		const saving = result.run(5)
		expect(frappe.cache.get(['count'])?.data).toBe(6)
		gate.resolve()
		await saving
		expect(frappe.cache.get(['count'])?.data).toBe(1)
	})

	it('a failed optimistic update keeps what realtime changed in between', async () => {
		const gate = deferred()
		const { result, frappe } = setup(
			() =>
				useFrappeMutation<unknown, string>({
					method: 'm.save',
					optimistic: {
						key: ['item'],
						update: (old, title) => ({ ...old, title }),
					},
				}),
			async () => {
				await gate.promise
				return failure
			},
		)
		frappe.cache.setData(['item'], { title: 'a', count: 1 })
		const saving = result.run('b')
		frappe.cache.setData(['item'], { title: 'b', count: 5 })
		gate.resolve()
		await saving
		expect(frappe.cache.get(['item'])?.data).toEqual({ title: 'a', count: 5 })
	})

	it('an empty cache entry is not passed to the update and stays empty on failure', async () => {
		const update = vi.fn((old: number[]) => [...old, 1])
		const { result, frappe } = setup(
			() =>
				useFrappeMutation({
					method: 'm.save',
					optimistic: { key: ['empty'], update },
				}),
			() => failure,
		)
		await result.run()
		expect(update).not.toHaveBeenCalled()
		expect(frappe.cache.get(['empty'])?.data).toBeUndefined()
	})

	it("two overlapping optimistic runs on one key, first fails: the second's change survives and the key is refetched after both", async () => {
		const gates = [deferred(), deferred()]
		let calls = 0
		const { result, frappe } = setup(
			() => ({
				list: useFrappeGetCall('m.list', undefined, ['list']),
				save: useFrappeMutation<unknown, { item: string; n: number }>({
					method: 'm.save',
					optimistic: { key: ['list'], update: (old, v) => [...old, v.item] },
					onError: () => undefined,
				}),
			}),
			async (req) => {
				if (req.url.endsWith('m.list')) return { data: ['server', ++calls] }
				const n = JSON.parse(req.data).n
				await gates[n]!.promise
				return n === 0 ? failure : { data: { message: 'ok' } }
			},
		)
		await waitFor(() => calls === 1)
		frappe.cache.setData(['list'], ['a'])
		const first = result.save.run({ item: 'b', n: 0 })
		expect(result.list.data.value).toEqual(['a', 'b'])
		const second = result.save.run({ item: 'c', n: 1 })
		expect(result.list.data.value).toEqual(['a', 'b', 'c'])
		gates[0]!.resolve()
		await first
		expect(result.list.data.value).toEqual(['a', 'c'])
		expect(calls).toBe(1)
		gates[1]!.resolve()
		await second
		await waitFor(() => calls === 2)
	})
})

describe('the write hooks', () => {
	it('useFrappeUpdateDoc still rejects on a failed request', async () => {
		const { result } = setup(
			() => useFrappeUpdateDoc(),
			() => failure,
		)
		await expect(result.updateDoc('ToDo', 'a', {})).rejects.toMatchObject({
			httpStatus: 417,
		})
		expect(result.isLoading.value).toBe(false)
	})
})
