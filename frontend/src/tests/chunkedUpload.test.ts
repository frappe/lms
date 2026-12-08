/** Files bigger than the site's chunk size upload in chunks with Frappe's chunk fields. */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { upload } = vi.hoisted(() => ({ upload: vi.fn() }))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	upload,
}))

import { FileUploadHandler } from 'frappe-ui'
import {
	chunkRanges,
	uploadBigFilesInChunks,
	uploadInChunks,
} from '@/utils/chunkedUpload'

describe('uploadInChunks', () => {
	beforeEach(() => {
		upload.mockReset().mockResolvedValue({ file_url: '/files/a.zip' })
		window.file_chunk_size = 4
	})

	it('splits a file into chunk-sized ranges', () => {
		expect(chunkRanges(10, 4)).toEqual([
			[0, 4],
			[4, 8],
			[8, 10],
		])
		expect(chunkRanges(4, 4)).toEqual([[0, 4]])
	})

	it('refuses a file over the maximum size before sending a chunk', async () => {
		window.max_file_size = 8
		await expect(
			uploadInChunks(new File(['123456789'], 'a.zip'))
		).rejects.toMatchObject({ kind: 'file-size' })
		expect(upload).not.toHaveBeenCalled()
		window.max_file_size = undefined
	})

	it('sends a file within the chunk size in one request', async () => {
		const file = new File(['1234'], 'a.zip')
		await uploadInChunks(file, { private: true })
		expect(upload).toHaveBeenCalledWith(file, { private: true })
	})

	it('sends a bigger file in chunks and reports progress over the whole file', async () => {
		const onProgress = vi.fn()
		upload.mockImplementation(async (_chunk, options) => {
			options.onProgress({
				loaded: _chunk.size,
				total: _chunk.size,
				percent: 100,
			})
			return { file_url: '/files/a.zip' }
		})
		const result = await uploadInChunks(new File(['0123456789'], 'a.zip'), {
			upload_endpoint: '/api/method/lms.lms.course_import_export.upload_zip',
			onProgress,
		})

		expect(result).toEqual({ file_url: '/files/a.zip' })
		const calls = upload.mock.calls
		expect(await Promise.all(calls.map(([chunk]) => chunk.text()))).toEqual([
			'0123',
			'4567',
			'89',
		])
		expect(calls.map(([chunk]) => chunk.name)).toEqual([
			'a.zip',
			'a.zip',
			'a.zip',
		])
		expect(calls[2][1]).toMatchObject({
			upload_endpoint: '/api/method/lms.lms.course_import_export.upload_zip',
			params: {
				chunk_index: 2,
				total_chunk_count: 3,
				chunk_byte_offset: 8,
				total_file_size: 10,
			},
		})
		expect(onProgress).toHaveBeenLastCalledWith({
			loaded: 10,
			total: 10,
			percent: 100,
		})
	})

	it('stops between chunks once aborted', async () => {
		const controller = new AbortController()
		upload.mockImplementation(async () => controller.abort())
		await expect(
			uploadInChunks(new File(['0123456789'], 'a.zip'), {
				signal: controller.signal,
			})
		).rejects.toMatchObject({ kind: 'abort' })
		expect(upload).toHaveBeenCalledTimes(1)
	})
	it('makes FileUploadHandler chunk a bigger file and keep its events', async () => {
		uploadBigFilesInChunks()
		const handler = new FileUploadHandler()
		const events: string[] = []
		for (const event of ['start', 'progress', 'finish'] as const) {
			handler.on(event, () => events.push(event))
		}
		await handler.upload(new File(['0123456789'], 'a.zip'), {})

		expect(upload).toHaveBeenCalledTimes(3)
		expect(events).toEqual(['start', 'finish'])
	})
})
