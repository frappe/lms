import { afterEach, describe, expect, it, vi } from 'vitest'
import { translate } from './helpers/translate'
import {
	uploadZip,
	ZIP_CHUNK_SIZE,
	ZIP_UPLOAD_ENDPOINT,
} from '@/utils/zipUpload'

vi.stubGlobal('__', translate)

const respond = (status: number, body: unknown) =>
	Promise.resolve(new Response(JSON.stringify(body), { status }))

describe('uploadZip', () => {
	afterEach(() => vi.unstubAllGlobals())

	it('sends each chunk with its offset so no request passes the server body limit', async () => {
		vi.stubGlobal('__', translate)
		const fetchMock = vi.fn(() => respond(200, { message: null }))
		fetchMock.mockImplementationOnce(() => respond(200, { message: null }))
		fetchMock.mockImplementationOnce(() => respond(200, { message: null }))
		fetchMock.mockImplementationOnce(() =>
			respond(200, { message: { name: 'FILE-1' } }),
		)
		vi.stubGlobal('fetch', fetchMock)
		const size = ZIP_CHUNK_SIZE * 2 + 5
		const progress = vi.fn()

		const saved = await uploadZip(
			new File([new Uint8Array(size)], 'pkg.zip'),
			progress,
		)

		expect(saved).toEqual({ name: 'FILE-1' })
		expect(fetchMock).toHaveBeenCalledTimes(3)
		const forms = fetchMock.mock.calls.map(
			(call) => (call as unknown as [string, RequestInit])[1].body as FormData,
		)
		expect(fetchMock.mock.calls[0]).toContain(ZIP_UPLOAD_ENDPOINT)
		expect(forms.map((form) => form.get('chunk_byte_offset'))).toEqual([
			'0',
			String(ZIP_CHUNK_SIZE),
			String(ZIP_CHUNK_SIZE * 2),
		])
		expect(forms.map((form) => (form.get('file') as File).size)).toEqual([
			ZIP_CHUNK_SIZE,
			ZIP_CHUNK_SIZE,
			5,
		])
		expect(forms[2].get('total_chunk_count')).toBe('3')
		expect(forms[2].get('total_file_size')).toBe(String(size))
		expect(progress).toHaveBeenLastCalledWith(size, size)
	})

	it('stops at a refused chunk and throws the server message', async () => {
		vi.stubGlobal('__', translate)
		const message = 'File size exceeded the maximum allowed size of 1 MB'
		const fetchMock = vi.fn(() =>
			respond(417, {
				_server_messages: JSON.stringify([JSON.stringify({ message })]),
			}),
		)
		vi.stubGlobal('fetch', fetchMock)

		await expect(
			uploadZip(new File([new Uint8Array(ZIP_CHUNK_SIZE * 3)], 'pkg.zip')),
		).rejects.toThrow(message)
		expect(fetchMock).toHaveBeenCalledTimes(1)
	})
})
