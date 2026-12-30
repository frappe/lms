/** Shared by the new course page, the Plan tab and the lesson blocks of a course built with AI. */

// The files the AI reads; the server allows the same.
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
	empty?: boolean
	videos_unread?: number
}

/** "Document · 12 pages", or what is happening to it now. */
export const sourceDetail = (source: MaterialSource): string => {
	if (source.status === 'Reading')
		return source.total
			? source.course
				? __('Reading lesson {0} of {1}').format(source.page, source.total)
				: __('Reading page {0} of {1}').format(source.page, source.total)
			: __('Getting ready to read')
	if (source.status === 'Failed')
		return (
			source.error ||
			(source.url
				? __("Couldn't read this page. Check it opens for everyone.")
				: source.course
				? __("Couldn't read some lessons. Try again.")
				: __("Couldn't read this file. Try a PDF or Word copy."))
		)
	if (source.course) {
		if (source.empty)
			return __('No lesson text to read yet')
		const lessons =
			source.pages === 1
				? __('Course · 1 lesson')
				: __('Course · {0} lessons').format(source.pages)
		// Lumi reads what a video says from its captions; one it could not read stays silent.
		const unread = source.videos_unread || 0
		if (!unread) return lessons
		return `${lessons} · ${
			unread === 1
				? __('1 video could not be read')
				: __('{0} videos could not be read').format(unread)
		}`
	}
	if (source.url) return __('Web page')
	return source.pages === 1
		? __('Document · 1 page')
		: __('Document · {0} pages').format(source.pages || 0)
}

// Files amber, web pages blue, courses green, so each kind reads at a glance.
export const sourceKind = (
	source: MaterialSource
): { tile: string; icon: string } => {
	if (source.url)
		return { tile: 'bg-surface-blue-2', icon: 'lucide-globe text-ink-blue-7' }
	if (source.course)
		return {
			tile: 'bg-surface-green-2',
			icon: 'lucide-book-open text-ink-green-7',
		}
	return {
		tile: 'bg-surface-amber-2',
		icon: 'lucide-file-text text-ink-amber-7',
	}
}

export const isReading = (sources: MaterialSource[]): boolean =>
	sources.some((source) => source.status === 'Reading')
