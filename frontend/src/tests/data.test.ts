import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const roles = ref<string[] | null>(null)
vi.mock('@framework/ui/composables/useUserRoles', () => ({
	useUserRoles: () => ({ roles }),
}))

import { can, resetPermissions, useCan } from '@/data/can'
import { resetDoctypeMeta } from '@/data/useDoctypeMeta'
import { useCount } from '@/data/useCount'
import { useSearch } from '@/data/useSearch'
import { useDocUpdates } from '@/data/realtime'
import {
	dropUnsetGetParams,
	resourceErrorMessage,
	submitResource,
} from '@/utils/resource'

const answer = (data: unknown) => new Response(JSON.stringify({ data }))
const fetchMock = (respond: (url: string) => Response | Promise<Response>) =>
	vi.stubGlobal(
		'fetch',
		vi.fn((url: string) => Promise.resolve(respond(String(url))))
	)
afterEach(() => vi.unstubAllGlobals())

describe('useCan', () => {
	const meta = {
		name: 'LMS Question',
		permissions: [
			{ role: 'LMS Instructor', permlevel: 0, read: 1, create: 1 },
			{ role: 'LMS Evaluator', permlevel: 1, read: 1, write: 1 },
		],
	}
	let releaseMeta: () => void
	let docAnswer: () => Response

	beforeEach(() => {
		roles.value = null
		resetPermissions()
		resetDoctypeMeta()
		docAnswer = () => answer({ has_permission: true })
		fetchMock((url) =>
			url.includes('/meta')
				? new Promise((resolve) => {
						releaseMeta = () => resolve(answer(meta))
				  })
				: docAnswer()
		)
	})

	const loadMeta = async () => {
		await flushPromises()
		releaseMeta()
		await flushPromises()
	}

	it('answers for a doctype from permlevel 0 rows of held roles, false until both load', async () => {
		expect(can('LMS Question', 'create')).toBe(false)
		roles.value = ['LMS Instructor']
		await loadMeta()
		expect(can('LMS Question', 'create')).toBe(true)
		expect(can('LMS Question', 'delete')).toBe(false)
	})

	it('ignores rows of higher permlevels', async () => {
		roles.value = ['LMS Evaluator']
		can('LMS Question', 'write')
		await loadMeta()
		expect(can('LMS Question', 'write')).toBe(false)
	})

	it('asks the server about one document and stays pending until it answers', async () => {
		const { data, isLoading } = useCan('LMS Quiz', 'write', 'QZ-1')
		expect([data.value, isLoading.value]).toEqual([undefined, true])
		await flushPromises()
		expect([data.value, isLoading.value]).toEqual([true, false])
		expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain(
			'perm_type=write'
		)
	})

	it('fails closed on an error', async () => {
		docAnswer = () =>
			new Response(JSON.stringify({ errors: [{ message: 'no' }] }), {
				status: 500,
			})
		const { data, isLoading, error } = useCan('LMS Quiz', 'write', 'QZ-3')
		await flushPromises()
		expect(data.value).toBeUndefined()
		expect(isLoading.value).toBe(false)
		expect(error.value).toBeTruthy()
		expect(can('LMS Quiz', 'write', 'QZ-3')).toBe(false)
	})

	it('refetches and follows the name it is given', async () => {
		const name = ref<string | undefined>('QZ-4')
		const { data, refetch } = useCan('LMS Quiz', 'write', name)
		await flushPromises()
		expect(data.value).toBe(true)

		docAnswer = () => answer({ has_permission: false })
		await refetch()
		await flushPromises()
		expect(data.value).toBe(false)

		name.value = 'QZ-5'
		await nextTick()
		expect(data.value).toBeUndefined()
		await flushPromises()
		expect(data.value).toBe(false)
	})
})

describe('useCount and useSearch', () => {
	it('counts again when the filters change', async () => {
		fetchMock((url) => answer(url.includes('filters') ? 3 : 9))
		const filters = ref<Record<string, unknown>>({})
		const count = useCount('LMS Question', filters)
		await flushPromises()
		expect(count.data).toBe(9)
		expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain(
			'/api/v2/doctype/LMS%20Question/count'
		)

		filters.value = { type: 'Choices' }
		await nextTick()
		await flushPromises()
		expect(count.data).toBe(3)
	})

	it('searches once typing pauses', async () => {
		vi.useFakeTimers()
		fetchMock(() => answer([]))
		const searchedFor = () =>
			vi
				.mocked(fetch)
				.mock.calls.map(([url]) =>
					new URL(String(url), 'http://x').searchParams.get('txt')
				)
		const text = ref('')
		useSearch('User', text, { debounce: 300 })
		await flushPromises()

		for (const typed of ['a', 'ad', 'ada']) {
			text.value = typed
			await nextTick()
			vi.advanceTimersByTime(100)
		}
		await flushPromises()
		expect(searchedFor()).toEqual([''])

		vi.advanceTimersByTime(300)
		await nextTick()
		await flushPromises()
		expect(searchedFor()).toEqual(['', 'ada'])
	})
})

describe('useDocUpdates', () => {
	function fakeSocket() {
		const listeners = new Map<string, Set<(data: unknown) => void>>()
		return {
			emit: vi.fn(),
			on: (event: string, handler: (data: unknown) => void) => {
				if (!listeners.has(event)) listeners.set(event, new Set())
				listeners.get(event)!.add(handler)
			},
			off: (event: string, handler: (data: unknown) => void) =>
				listeners.get(event)?.delete(handler),
			serverSends: (event: string, data: unknown) =>
				listeners.get(event)?.forEach((handler) => handler(data)),
			listening: () => [...listeners.values()].reduce((n, s) => n + s.size, 0),
		}
	}

	const follow = (
		socket: ReturnType<typeof fakeSocket>,
		doctype: string,
		name: string | undefined,
		onUpdate: () => void
	) =>
		mount(
			defineComponent({
				setup: () => useDocUpdates(doctype, name, onUpdate),
				render: () => null,
			}),
			{ global: { provide: { $socket: socket } } }
		)

	it('joins the doctype room, hears its rows and leaves on unmount', () => {
		const socket = fakeSocket()
		const onUpdate = vi.fn()
		const wrapper = follow(socket, 'LMS Course', undefined, onUpdate)
		expect(socket.emit).toHaveBeenCalledWith('doctype_subscribe', 'LMS Course')

		socket.serverSends('list_update', { doctype: 'LMS Batch', name: 'b' })
		socket.serverSends('list_update', { doctype: 'LMS Course', name: 'c' })
		expect(onUpdate).toHaveBeenCalledTimes(1)

		wrapper.unmount()
		expect(socket.emit).toHaveBeenLastCalledWith(
			'doctype_unsubscribe',
			'LMS Course'
		)
		expect(socket.listening()).toBe(0)
	})

	it('leaves the doctype room only when its last holder goes', () => {
		const socket = fakeSocket()
		const first = follow(socket, 'LMS Quiz', undefined, vi.fn())
		const second = follow(socket, 'LMS Quiz', undefined, vi.fn())
		expect(socket.emit).toHaveBeenCalledTimes(1)
		first.unmount()
		expect(socket.emit).toHaveBeenCalledTimes(1)
		second.unmount()
		expect(socket.emit).toHaveBeenLastCalledWith(
			'doctype_unsubscribe',
			'LMS Quiz'
		)
	})

	it('hears only its own document', () => {
		const socket = fakeSocket()
		const onUpdate = vi.fn()
		follow(socket, 'LMS Course', 'c1', onUpdate)
		expect(socket.emit).toHaveBeenCalledWith(
			'doc_subscribe',
			'LMS Course',
			'c1'
		)
		socket.serverSends('doc_update', { doctype: 'LMS Course', name: 'c2' })
		socket.serverSends('doc_update', { doctype: 'LMS Course', name: 'c1' })
		expect(onUpdate).toHaveBeenCalledOnce()
	})

	it('stays quiet when the server refuses the join', () => {
		// A refused join gets no reply at all from the server.
		const socket = fakeSocket()
		const onUpdate = vi.fn()
		const wrapper = follow(socket, 'LMS Quiz', undefined, onUpdate)
		expect(() => wrapper.unmount()).not.toThrow()
		expect(onUpdate).not.toHaveBeenCalled()
	})
})

describe('the resource fetcher', () => {
	it('leaves unset params out of a GET and keeps a POST body as it is', () => {
		const get = dropUnsetGetParams({
			url: 'lms.x',
			method: 'GET',
			params: { course: 'c', student_view: null, chapter: undefined, n: 0 },
		})
		expect(get).toEqual({
			url: 'lms.x',
			method: 'GET',
			params: { course: 'c', n: 0 },
		})
		const post = { method: 'POST', params: { reason: null } }
		expect(dropUnsetGetParams(post)).toBe(post)
	})

	it.each([
		[{ messages: ['Quiz is locked'] }, 'Quiz is locked'],
		['Title is required', 'Title is required'],
		[{ messages: ['Internal Server Error'] }, 'Try again'],
		[new TypeError('Failed to fetch'), 'Try again'],
	])('shows %o as %s', (error, message) => {
		expect(resourceErrorMessage(error, 'Try again')).toBe(message)
	})

	// Mirrors frappe-ui resources.js: onSuccess runs inside the try whose catch
	// calls onError and rethrows.
	const fakeResource = <T>(run: () => Promise<T>) => ({
		submit: async (_params: unknown, options: Record<string, any>) => {
			try {
				const data = await run()
				options.onSuccess?.(data)
				return data
			} catch (error) {
				options.onError?.(error)
				throw error
			}
		},
	})

	it('blocks on validate without sending anything', async () => {
		const run = vi.fn()
		const onError = vi.fn()
		await submitResource(
			fakeResource(run),
			{},
			{
				validate: () => 'Title is required',
				onError,
			}
		)
		expect(run).not.toHaveBeenCalled()
		expect(onError).toHaveBeenCalledWith('Title is required')
	})

	it('swallows a failed request once onError has reported it', async () => {
		const onError = vi.fn()
		const failure = { messages: ['Chapter is locked'] }
		await expect(
			submitResource(
				fakeResource(() => Promise.reject(failure)),
				{},
				{ onError }
			)
		).resolves.toBeUndefined()
		expect(onError).toHaveBeenCalledOnce()
	})

	it('rethrows a bug in onSuccess without calling the save a failure', async () => {
		// Reporting a saved record as failed made a moderator retry and create a duplicate chapter.
		const bug = new TypeError('x is undefined')
		const onError = vi.fn()
		await expect(
			submitResource(
				fakeResource(() => Promise.resolve('saved')),
				{},
				{
					async onSuccess() {
						throw bug
					},
					onError,
				}
			)
		).rejects.toBe(bug)
		expect(onError).not.toHaveBeenCalled()
	})

	it('rethrows a failure that never reached onError', async () => {
		const boom = new Error('before reporting')
		await expect(
			submitResource({ submit: () => Promise.reject(boom) })
		).rejects.toBe(boom)
	})
})
