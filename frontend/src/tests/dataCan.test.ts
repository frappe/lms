import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'

const roles = ref<string[] | null>(null)
vi.mock('@framework/ui/composables/useUserRoles', () => ({
	useUserRoles: () => ({ roles }),
}))

import { can, resetPermissions, useCan } from '@/data/can'
import { resetDoctypeMeta } from '@/data/useDoctypeMeta'

const meta = {
	name: 'LMS Question',
	permissions: [
		{ role: 'LMS Instructor', permlevel: 0, read: 1, create: 1 },
		{ role: 'LMS Evaluator', permlevel: 1, read: 1, write: 1 },
	],
}

function answer(data: unknown) {
	return new Response(JSON.stringify({ data }))
}

let releaseMeta: () => void
let docAnswer: () => Response
beforeEach(() => {
	roles.value = null
	resetPermissions()
	resetDoctypeMeta()
	docAnswer = () => answer({ has_permission: true })
	vi.stubGlobal(
		'fetch',
		vi.fn((url: string) => {
			if (url.includes('/meta'))
				return new Promise((resolve) => {
					releaseMeta = () => resolve(answer(meta))
				})
			return Promise.resolve(docAnswer())
		})
	)
})
afterEach(() => vi.unstubAllGlobals())

describe('can', () => {
	it('is false until both roles and meta have loaded', async () => {
		expect(can('LMS Question', 'create')).toBe(false)
		roles.value = ['LMS Instructor']
		expect(can('LMS Question', 'create')).toBe(false)
		await flushPromises()
		releaseMeta()
		await flushPromises()
		expect(can('LMS Question', 'create')).toBe(true)
		expect(can('LMS Question', 'delete')).toBe(false)
	})

	it('ignores rows of other roles and of higher permlevels', async () => {
		roles.value = ['LMS Evaluator']
		can('LMS Question', 'write')
		await flushPromises()
		releaseMeta()
		await flushPromises()
		expect(can('LMS Question', 'read')).toBe(false)
		expect(can('LMS Question', 'write')).toBe(false)
	})

	it('asks the server about one document and is false until it answers', async () => {
		expect(can('LMS Question', 'write', 'Q-1')).toBe(false)
		await flushPromises()
		expect(can('LMS Question', 'write', 'Q-1')).toBe(true)
		const [url] = vi.mocked(fetch).mock.calls[0]
		expect(String(url)).toContain('perm_type=write')
	})
})

describe('useCan', () => {
	it('is pending with no data until the server answers', async () => {
		const { data, isLoading, error } = useCan('LMS Quiz', 'write', 'QZ-1')
		expect(data.value).toBeUndefined()
		expect(isLoading.value).toBe(true)
		await flushPromises()
		expect(data.value).toBe(true)
		expect(isLoading.value).toBe(false)
		expect(error.value).toBeNull()
	})

	it('answers false for a document the user may not write', async () => {
		docAnswer = () => answer({ has_permission: false })
		const { data, isLoading } = useCan('LMS Quiz', 'write', 'QZ-2')
		await flushPromises()
		expect(data.value).toBe(false)
		expect(isLoading.value).toBe(false)
	})

	it('keeps data undefined on an error, and can() fails closed', async () => {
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

	it('answers for the doctype when no name is given', async () => {
		const { data, isLoading } = useCan('LMS Question', 'create')
		roles.value = ['LMS Instructor']
		expect(isLoading.value).toBe(true)
		await flushPromises()
		releaseMeta()
		await flushPromises()
		expect(data.value).toBe(true)
		expect(isLoading.value).toBe(false)
	})
})
