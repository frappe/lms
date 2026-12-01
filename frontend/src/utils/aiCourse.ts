/** Shared by the new course page, the Plan tab and the lesson blocks of a course built with AI. */

// What the AI reads: documents. Kept in step with SourcesPanel's uploader.
export const MATERIAL_TYPES = ['.pdf', '.docx', '.txt', '.md']

export interface MaterialSource {
	title: string
	status?: string
	pages?: number
	course?: string
	url?: string
	page?: number
	total?: number
	error?: string | null
}

/** "Document · 12 pages", or what is happening to it now. */
export const sourceDetail = (source: MaterialSource): string => {
	if (source.status === 'Reading')
		return source.total
			? __('Reading page {0} of {1}').format(source.page, source.total)
			: __('Reading')
	if (source.status === 'Failed')
		return source.error || __('Could not be read. Remove it and add it again.')
	if (source.course)
		return source.pages === 1
			? __('Course · 1 lesson')
			: __('Course · {0} lessons').format(source.pages)
	if (source.url) return __('Web page')
	return source.pages === 1
		? __('Document · 1 page')
		: __('Document · {0} pages').format(source.pages || 0)
}

export const sourceIcon = (source: MaterialSource): string =>
	source.course
		? 'lucide-book-open'
		: source.url
		? 'lucide-globe'
		: 'lucide-file-text'

export const isReading = (sources: MaterialSource[]): boolean =>
	sources.some((source) => source.status === 'Reading')
