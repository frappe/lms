import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { flushPromises } from '@vue/test-utils'

const roles = ref<string[] | null>(null)
vi.mock('@framework/ui/composables/useUserRoles', () => ({
	useUserRoles: () => ({ roles }),
}))

import { can, resetPermissions } from '@/data/can'
import { resetDoctypeMeta } from '@/data/useDoctypeMeta'

const meta = {
	name: 'LMS Question',
	permissions: [
		{ role: 'Course Creator', permlevel: 0, read: 1, create: 1 },
		{ role: 'Batch Evaluator', permlevel: 1, read: 1, write: 1 },
	],
}

function answer(data: unknown) {
	return new Response(JSON.stringify({ data }))
}

let releaseMeta: () => void
beforeEach(() => {
	roles.value = null
	resetPermissions()
	resetDoctypeMeta()
	vi.stubGlobal(
		'fetch',
		vi.fn((url: string) => {
			if (url.includes('/meta'))
				return new Promise((resolve) => {
					releaseMeta = () => resolve(answer(meta))
				})
			return Promise.resolve(answer({ has_permission: true }))
		})
	)
})
afterEach(() => vi.unstubAllGlobals())

describe('can', () => {
	it('is false until both roles and meta have loaded', async () => {
		expect(can('LMS Question', 'create')).toBe(false)
		roles.value = ['Course Creator']
		expect(can('LMS Question', 'create')).toBe(false)
		await flushPromises()
		releaseMeta()
		await flushPromises()
		expect(can('LMS Question', 'create')).toBe(true)
		expect(can('LMS Question', 'delete')).toBe(false)
	})

	it('ignores rows of other roles and of higher permlevels', async () => {
		roles.value = ['Batch Evaluator']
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
