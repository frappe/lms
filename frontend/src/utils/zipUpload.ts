import { uploadInChunks } from '@/utils/chunkedUpload'

// Frappe's upload_file takes no chunks before 17, so course archives and SCORM
// packages upload through LMS's own method. Without v16 support, uploadFile does.
export const ZIP_UPLOAD_ENDPOINT =
	'/api/method/lms.lms.course_transfer.upload.upload_zip'

/** Upload a ZIP in chunks and return the saved File. */
export const uploadZip = (
	file: File,
	onProgress?: (uploaded: number, total: number) => void,
): Promise<any> => uploadInChunks(ZIP_UPLOAD_ENDPOINT, file, {}, onProgress)
