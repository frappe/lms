// Frappe's own default chunk size, under the web server's request body limit.
export const CHUNK_SIZE = 25 * 1024 * 1024

export interface UploadFields {
	private?: boolean
	folder?: string
	doctype?: string
	docname?: string
	fieldname?: string
}

const serverMessage = (body: any): string | undefined => {
	try {
		return JSON.parse(JSON.parse(body._server_messages)[0]).message
	} catch {
		return body?.message || undefined
	}
}

/** Post a file in chunks to an endpoint that takes them, and return what the last chunk returns. */
export async function uploadInChunks(
	endpoint: string,
	file: File,
	fields: Record<string, string> = {},
	onProgress?: (uploaded: number, total: number) => void,
	signal?: AbortSignal
): Promise<any> {
	const chunkCount = Math.max(1, Math.ceil(file.size / CHUNK_SIZE))
	let saved
	for (let index = 0; index < chunkCount; index++) {
		const offset = index * CHUNK_SIZE
		const form = new FormData()
		for (const [key, value] of Object.entries(fields)) form.append(key, value)
		form.append('file', file.slice(offset, offset + CHUNK_SIZE), file.name)
		form.append('chunk_index', String(index))
		form.append('total_chunk_count', String(chunkCount))
		form.append('chunk_byte_offset', String(offset))
		form.append('total_file_size', String(file.size))

		const response = await fetch(endpoint, {
			method: 'POST',
			credentials: 'include',
			headers: { 'X-Frappe-CSRF-Token': window.csrf_token || '' },
			body: form,
			signal,
		})
		const body = await response.json().catch(() => ({}))
		if (!response.ok) {
			throw new Error(serverMessage(body) || __('Error Uploading File'))
		}
		saved = body.message
		onProgress?.(Math.min(offset + CHUNK_SIZE, file.size), file.size)
	}
	return saved
}

/** Upload a file in chunks through Frappe's upload_file, or Learning's for learners and on Frappe before 17. */
export function uploadFile(
	file: File,
	fields: UploadFields = {},
	onProgress?: (uploaded: number, total: number) => void,
	signal?: AbortSignal
): Promise<any> {
	const endpoint = window.uploads_through_frappe
		? '/api/method/upload_file'
		: '/api/method/lms.lms.uploads.upload_file'
	const form: Record<string, string> = {
		// Private unless the caller says otherwise, like frappe-ui's FileUploader.
		is_private: fields.private === false ? '0' : '1',
		folder: fields.folder || 'Home',
	}
	for (const key of ['doctype', 'docname', 'fieldname'] as const) {
		if (fields[key]) form[key] = fields[key] as string
	}
	return uploadInChunks(endpoint, file, form, onProgress, signal)
}
