import {
	FileUploadHandler,
	upload,
	UploadError,
	type UploadedFile,
	type UploadOptions,
} from 'frappe-ui'

/** Start and end byte of each chunk of a file of `size` bytes. */
export function chunkRanges(
	size: number,
	chunkSize: number
): [number, number][] {
	const ranges: [number, number][] = []
	for (let start = 0; start < size; start += chunkSize) {
		ranges.push([start, Math.min(start + chunkSize, size)])
	}
	return ranges
}

/** True when `file` is bigger than the site's `file_chunk_size`, so one request may hit nginx's body limit. */
export const isChunkedUpload = (file: File | null): file is File =>
	Boolean(file && window.file_chunk_size && file.size > window.file_chunk_size)

/**
 * frappe-ui's `upload()`, sent in chunks with Frappe's chunk fields when the
 * file is bigger than the chunk size. Progress covers the whole file.
 */
export async function uploadInChunks(
	file: File,
	options: UploadOptions = {}
): Promise<UploadedFile> {
	if (!isChunkedUpload(file)) return upload(file, options)
	// frappe-ui checks the size of each chunk, not the file, so check the whole file here.
	if (window.max_file_size && file.size > window.max_file_size) {
		throw new UploadError(
			__('File size exceeded the maximum allowed size of {0} MB.', [
				Math.round(window.max_file_size / 1024 / 1024),
			]),
			{ kind: 'file-size' }
		)
	}
	const ranges = chunkRanges(file.size, window.file_chunk_size as number)
	let result!: UploadedFile
	for (const [index, [start, end]] of ranges.entries()) {
		if (options.signal?.aborted) {
			throw new UploadError('Upload cancelled', { kind: 'abort' })
		}
		const chunk = new File([file.slice(start, end)], file.name, {
			type: file.type,
		})
		result = await upload(chunk, {
			...options,
			params: {
				...options.params,
				chunk_index: index,
				total_chunk_count: ranges.length,
				chunk_byte_offset: start,
				total_file_size: file.size,
			},
			onProgress: ({ loaded }) =>
				options.onProgress?.({
					loaded: start + loaded,
					total: file.size,
					percent: Math.round(((start + loaded) / file.size) * 100),
				}),
		})
	}
	return result
}

/** Makes FileUploadHandler, and so frappe-ui's FileUploader, send big files through `uploadInChunks`. */
export function uploadBigFilesInChunks(): void {
	// shortcut: FileUploadHandler sends a file in one request, which nginx refuses above its body limit; drop when frappe-ui uploads in chunks
	const uploadWhole = FileUploadHandler.prototype.upload
	FileUploadHandler.prototype.upload = function (file, options) {
		if (!isChunkedUpload(file)) return uploadWhole.call(this, file, options)
		this.trigger('start')
		const onProgress = ({ loaded, total }: { loaded: number; total: number }) =>
			this.trigger('progress', { uploaded: loaded, total })
		return uploadInChunks(file, { ...options, onProgress }).then(
			(result) => {
				this.trigger('finish')
				return result
			},
			(error: UploadError) => {
				this.failed = true
				this.trigger('error', error.response)
				throw error
			}
		)
	}
}
