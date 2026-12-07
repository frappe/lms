import { beforeEach, describe, expect, it, vi } from 'vitest'

const { submit, urls } = vi.hoisted(() => ({
	submit: vi.fn(),
	urls: [] as string[],
}))

vi.mock('frappe-ui', () => ({
	toast: { success: vi.fn(), error: vi.fn() },
	useCall: ({ url }: { url: string }) => {
		urls.push(url)
		return { submit }
	},
}))

import { useBulkDeleteDocs } from '@/utils/bulkDelete'

const names = (count: number) =>
	new Set(Array.from({ length: count }, (_, index) => `Q-${index}`))

describe('useBulkDeleteDocs', () => {
	beforeEach(() => {
		submit.mockReset()
		urls.length = 0
		vi.stubGlobal('__', (text: string) => text)
	})

	it('deletes through the v2 endpoint in chunks below the queueing threshold', async () => {
		submit.mockImplementation(async ({ names }: { names: string[] }) => ({
			deleted: names,
			failed: [],
		}))
		const selections = names(45)
		const result = await useBulkDeleteDocs('LMS Quiz')(selections)

		expect(urls).toEqual(['/api/v2/document/LMS%20Quiz/bulk_delete'])
		expect(
			submit.mock.calls.map(([params]) => params.names.length)
		).toEqual([20, 20, 5])
		expect(result).toEqual({ deleted: 45, failed: [], firstError: undefined })
		expect(selections.size).toBe(0)
	})

	it('keeps rows the server could not delete selected', async () => {
		submit.mockResolvedValue({
			deleted: ['Q-0'],
			failed: [{ name: 'Q-1', error: 'Not permitted' }],
		})
		const selections = names(2)
		const result = await useBulkDeleteDocs('LMS Quiz')(selections)

		expect(result).toEqual({
			deleted: 1,
			failed: ['Q-1'],
			firstError: 'Not permitted',
		})
		expect([...selections]).toEqual(['Q-1'])
	})

	it('reports a queued job or a failed request as failed rows', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {})
		submit.mockResolvedValueOnce({ job_id: 'job-1' })
		const result = await useBulkDeleteDocs('LMS Quiz')(names(1))

		expect(result.failed).toEqual(['Q-0'])
		expect(result.firstError).toContain('queued')
	})
})
