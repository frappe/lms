import { uploadInChunks } from '@/utils/chunkedUpload'

// upload_file refuses a ZIP from anyone without desk access, which is every LMS
// role, so course archives and SCORM packages upload through LMS's own method.
// Once frappe/lms#3557 gives LMS roles desk access, this can use uploadFile.
export const ZIP_UPLOAD_ENDPOINT =
	'/api/method/lms.lms.course_transfer.upload.upload_zip'

/** Upload a ZIP in chunks and return the saved File. */
export const uploadZip = (
	file: File,
	onProgress?: (uploaded: number, total: number) => void,
): Promise<any> => uploadInChunks(ZIP_UPLOAD_ENDPOINT, file, {}, onProgress)
