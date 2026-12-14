import { beforeEach, describe, expect, it, vi } from 'vitest'

const { upload } = vi.hoisted(() => ({ upload: vi.fn() }))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	upload,
}))

import { FileUploadHandler, UploadError } from 'frappe-ui'
import {
	chunkRanges,
	uploadBigFilesInChunks,
	uploadInChunks,
} from '@/utils/chunkedUpload'
import { uploadErrorMessage } from '@/utils/uploadErrorMessage'
import { useBulkDeleteDocs } from '@/utils/bulkDelete'
import { installFrappe } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

const file = (text: string) => new File([text], 'a.zip')

describe('uploadInChunks', () => {
	beforeEach(() => {
		upload.mockReset().mockResolvedValue({ file_url: '/files/a.zip' })
		window.file_chunk_size = 4
		window.max_file_size = undefined
	})

	it.each([
		[
			10,
			[
				[0, 4],
				[4, 8],
				[8, 10],
			],
		],
		[4, [[0, 4]]],
	])('splits %i bytes into chunk ranges', (size, ranges) => {
		expect(chunkRanges(size, 4)).toEqual(ranges)
	})

	it('refuses a file over the maximum size before sending a chunk', async () => {
		window.max_file_size = 8
		await expect(uploadInChunks(file('123456789'))).rejects.toMatchObject({
			kind: 'file-size',
		})
		expect(upload).not.toHaveBeenCalled()
	})

	it('sends a file within the chunk size in one request', async () => {
		const small = file('1234')
		await uploadInChunks(small, { private: true })
		expect(upload).toHaveBeenCalledWith(small, { private: true })
	})

	it('sends a bigger file in chunks with progress over the whole file', async () => {
		const onProgress = vi.fn()
		upload.mockImplementation(async (chunk, options) => {
			options.onProgress({
				loaded: chunk.size,
				total: chunk.size,
				percent: 100,
			})
			return { file_url: '/files/a.zip' }
		})
		await uploadInChunks(file('0123456789'), { onProgress })

		const calls = upload.mock.calls
		expect(await Promise.all(calls.map(([chunk]) => chunk.text()))).toEqual([
			'0123',
			'4567',
			'89',
		])
		expect(calls[2][1].params).toEqual({
			chunk_index: 2,
			total_chunk_count: 3,
			chunk_byte_offset: 8,
			total_file_size: 10,
		})
		expect(onProgress.mock.calls.map(([p]) => p.percent)).toEqual([40, 80, 100])
	})

	it('stops between chunks once aborted', async () => {
		const controller = new AbortController()
		upload.mockImplementation(async () => controller.abort())
		await expect(
			uploadInChunks(file('0123456789'), { signal: controller.signal })
		).rejects.toMatchObject({ kind: 'abort' })
		expect(upload).toHaveBeenCalledOnce()
	})

	it('makes FileUploadHandler chunk a bigger file and keep its events', async () => {
		uploadBigFilesInChunks()
		const handler = new FileUploadHandler()
		const events: string[] = []
		for (const event of ['start', 'finish'] as const)
			handler.on(event, () => events.push(event))
		await handler.upload(file('0123456789'), {})
		expect(upload).toHaveBeenCalledTimes(3)
		expect(events).toEqual(['start', 'finish'])
	})
})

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
			data: { exc_type: 'PermissionError', _error_message: 'Not allowed' },
		}))
		const result = await useBulkDeleteDocs('LMS Quiz')(names(1))
		expect(result).toEqual({
			deleted: 0,
			failed: ['Q-0'],
			firstError: 'Not allowed',
		})
	})
})
