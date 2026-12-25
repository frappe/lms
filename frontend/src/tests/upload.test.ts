import { describe, expect, it, vi } from 'vitest'
import { UploadError } from 'frappe-ui'
import { uploadErrorMessage } from '@/utils/uploadErrorMessage'
import { useBulkDeleteDocs } from '@/utils/bulkDelete'
import { installFrappe } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

describe('uploadErrorMessage', () => {
	it.each([
		['Only image file is allowed.', 'Only image file is allowed.'],
		[
			new UploadError('Request failed', {
				kind: 'server',
				messages: ['File too large', 'Second'],
			}),
			'File too large',
		],
		[new UploadError('Network down', { kind: 'network' }), 'Network down'],
		[{}, 'Error Uploading File'],
	])('shows %o as %s', (error, message) => {
		expect(uploadErrorMessage(error)).toBe(message)
	})
})

describe('useBulkDeleteDocs', () => {
	const names = (count: number) =>
		new Set(Array.from({ length: count }, (_, index) => `Q-${index}`))
	let requests: MockRequest[]
	const serve = (answer: (names: string[]) => unknown) =>
		({ requests } = installFrappe((req) => ({
			data: { data: answer(JSON.parse(req.data).names) },
		})))

	it('deletes in chunks below the queueing threshold', async () => {
		serve((names) => ({ deleted: names, failed: [] }))
		const selections = names(45)
		const result = await useBulkDeleteDocs('LMS Quiz')(selections)

		expect(requests.map((req) => [req.method, req.url])).toEqual(
			new Array(3).fill(['POST', '/api/v2/document/LMS%20Quiz/bulk_delete'])
		)
		expect(requests.map((req) => JSON.parse(req.data).names.length)).toEqual([
			20, 20, 5,
		])
		expect(result).toEqual({ deleted: 45, failed: [], firstError: undefined })
		expect(selections.size).toBe(0)
	})

	it('keeps rows the server could not delete selected', async () => {
		serve(() => ({
			deleted: ['Q-0'],
			failed: [{ name: 'Q-1', error: 'Not permitted' }],
		}))
		const selections = names(2)
		const result = await useBulkDeleteDocs('LMS Quiz')(selections)
		expect(result).toEqual({
			deleted: 1,
			failed: ['Q-1'],
			firstError: 'Not permitted',
		})
		expect([...selections]).toEqual(['Q-1'])
	})

	it('reports a queued job as failed rows', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {})
		serve(() => ({ job_id: 'job-1' }))
		const result = await useBulkDeleteDocs('LMS Quiz')(names(1))
		expect(result.failed).toEqual(['Q-0'])
		expect(result.firstError).toContain('queued')
	})

	it('reports the server message of a failed chunk', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {})
		installFrappe(() => ({
			status: 403,
			data: {
				exc_type: 'PermissionError',
				_server_messages: JSON.stringify([
					JSON.stringify({ message: 'Not allowed', raise_exception: 1 }),
				]),
			},
		}))
		const result = await useBulkDeleteDocs('LMS Quiz')(names(1))
		expect(result).toEqual({
			deleted: 0,
			failed: ['Q-0'],
			firstError: 'Not allowed',
		})
	})
})
