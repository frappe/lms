import { ref } from 'vue'
import type { FileArgs } from 'frappe-js-sdk/lib/file/types'
import { useFrappe } from '../context'
import type { FrappeError } from '../types'

export interface FrappeFileUploadResponse {
	name: string
	owner: string
	creation: string
	modified: string
	modified_by: string
	docstatus: 0 | 1 | 2
	idx: number
	file_name: string
	is_private: 0 | 1
	is_home_folder: 0 | 1
	is_attachments_folder: 0 | 1
	file_size: number
	file_url: string
	folder: string
	is_folder: 0 | 1
	attached_to_doctype: string
	attached_to_name: string
	content_hash: string
	uploaded_to_dropbox: 0 | 1
	uploaded_to_google_drive: 0 | 1
	doctype: 'File'
}

/**
 * @example
 * const { upload, progress, loading, error } = useFrappeFileUpload()
 * const file = await upload(input.files[0], { doctype: 'User', docname: 'a@b.c', fieldname: 'user_image', isPrivate: true })
 */
export function useFrappeFileUpload<T = any>() {
	const { file } = useFrappe()
	const progress = ref(0)
	const loading = ref(false)
	const error = ref<FrappeError | null>(null)
	const isCompleted = ref(false)

	const reset = () => {
		progress.value = 0
		loading.value = false
		error.value = null
		isCompleted.value = false
	}

	const upload = async (
		f: File,
		args: FileArgs<T>,
		apiPath?: string,
	): Promise<FrappeFileUploadResponse> => {
		reset()
		loading.value = true
		try {
			const response = await file.uploadFile(
				f,
				args,
				(uploaded, total) => {
					if (total) progress.value = Math.round((uploaded / total) * 100)
				},
				apiPath,
			)
			isCompleted.value = true
			progress.value = 100
			loading.value = false
			return response.data.message
		} catch (err) {
			error.value = err as FrappeError
			loading.value = false
			throw err
		}
	}

	return { upload, progress, loading, isCompleted, error, reset }
}
