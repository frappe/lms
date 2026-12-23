import { beforeEach, describe, expect, it, vi } from 'vitest'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, Respond } from './helpers/frappe'
// @ts-expect-error index.js has no type declarations
import { createLMSCategory, getMetaInfo, updateMetaInfo } from '@/utils'
import { getFullNames } from '@/utils/userNames'
import { Program } from '@/utils/program'
import { flushPromises } from '@vue/test-utils'

const { toast, mountBlock } = vi.hoisted(() => ({
	toast: { success: vi.fn(), error: vi.fn() },
	mountBlock: vi.fn(),
}))
vi.mock('@/stores/user', () => ({
	usersStore: () => ({ userResource: { data: { name: 'a@x.com' } } }),
}))
vi.mock('@/utils/blockMount', () => ({ mountBlock, mountPreview: vi.fn() }))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	toast,
}))

let requests: MockRequest[]
const serve = (respond: Respond) => ({ requests } = installFrappe(respond))
const params = (req: MockRequest) =>
	req.method === 'GET' ? Object.fromEntries(req.params) : JSON.parse(req.data)

beforeEach(() => vi.clearAllMocks())

describe('utils data calls', () => {
	it('creates a category through a POST and returns its name', async () => {
		serve(() => message({ name: 'Design' }))
		expect(await createLMSCategory('Design')).toBe('Design')
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('frappe.client.insert')
		expect(params(requests[0]).doc).toEqual({
			doctype: 'LMS Category',
			category: 'Design',
		})
		expect(toast.success).toHaveBeenCalled()
	})

	it('shows the server message when a category cannot be created', async () => {
		serve(() => ({
			status: 417,
			data: {
				_server_messages: JSON.stringify([
					JSON.stringify({ message: 'Duplicate' }),
				]),
			},
		}))
		expect(await createLMSCategory('Design')).toBeUndefined()
		expect(toast.error).toHaveBeenCalledWith('Duplicate')
	})

	it('reads meta tags through a GET into the meta object', async () => {
		serve(() =>
			message([
				{ key: 'description', value: 'About' },
				{ key: 'keywords', value: 'lms' },
			])
		)
		const meta = { description: '', keywords: '' }
		await getMetaInfo('courses', 'courses/a', meta)
		expect(requests[0].method).toBe('GET')
		expect(methodOf(requests[0])).toBe('lms.lms.page_meta.get_meta_info')
		expect(params(requests[0])).toEqual({ type: 'courses', route: 'courses/a' })
		expect(meta).toEqual({ description: 'About', keywords: 'lms' })
	})

	it('saves meta tags through a POST and reports a failure', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {})
		serve(() => ({ status: 403, data: { exc_type: 'PermissionError' } }))
		await updateMetaInfo('courses', 'courses/a', {
			description: 'd',
			keywords: 'k',
		})
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('lms.lms.page_meta.update_meta_info')
		expect(toast.error).toHaveBeenCalled()
	})

	it('maps user IDs to full names, keeping Administrator and marking the gone', async () => {
		serve(() => message([{ name: 'a@x.com', full_name: 'Ann' }]))
		expect(
			await getFullNames(['a@x.com', 'Administrator', 'gone@x.com'])
		).toEqual({
			'a@x.com': 'Ann',
			Administrator: 'Administrator',
			'gone@x.com': 'Unknown',
		})
		expect(methodOf(requests[0])).toBe('frappe.client.get_list')
	})

	it.each([
		[message('SUB-1'), 'SUB-1'],
		[{ status: 500, data: {} }, 'new'],
	])("opens the learner's own exercise submission", async (response, id) => {
		serve(() => response)
		new Program({
			data: { exercise: 'EX-1' },
			api: {},
			readOnly: true,
		}).render()
		await flushPromises()
		expect(requests[0].method).toBe('GET')
		expect(Object.fromEntries(requests[0].params)).toEqual({ exercise: 'EX-1' })
		expect(mountBlock.mock.calls[0][2].props.submissionID).toBe(id)
	})
})
