// upload_file refuses a ZIP from anyone without desk access, which is every LMS
// role, so course archives and SCORM packages upload through LMS's own method.
export const ZIP_UPLOAD_ENDPOINT = '/api/method/lms.lms.api.upload_zip'

// Frappe's own default chunk size, under the web server's request body limit.
export const ZIP_CHUNK_SIZE = 25 * 1024 * 1024

const serverMessage = (body: any): string | undefined => {
	try {
		return JSON.parse(JSON.parse(body._server_messages)[0]).message
	} catch {
		return body?.message || undefined
	}
}

/** Upload a ZIP in chunks and return the saved File. */
export async function uploadZip(
	file: File,
	onProgress?: (uploaded: number, total: number) => void,
): Promise<any> {
	const chunkCount = Math.max(1, Math.ceil(file.size / ZIP_CHUNK_SIZE))
	let saved
	for (let index = 0; index < chunkCount; index++) {
		const offset = index * ZIP_CHUNK_SIZE
		const form = new FormData()
		form.append('file', file.slice(offset, offset + ZIP_CHUNK_SIZE), file.name)
		form.append('chunk_index', String(index))
		form.append('total_chunk_count', String(chunkCount))
		form.append('chunk_byte_offset', String(offset))
		form.append('total_file_size', String(file.size))

		const response = await fetch(ZIP_UPLOAD_ENDPOINT, {
			method: 'POST',
			credentials: 'include',
			headers: { 'X-Frappe-CSRF-Token': window.csrf_token || '' },
			body: form,
		})
		const body = await response.json().catch(() => ({}))
		if (!response.ok) {
			throw new Error(serverMessage(body) || __('Error Uploading File'))
		}
		saved = body.message
		onProgress?.(Math.min(offset + ZIP_CHUNK_SIZE, file.size), file.size)
	}
	return saved
}
