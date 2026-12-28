import { safeUrl } from './safeUrl'

// EditorJS blocks build their own DOM outside Vue, so neither v-safe-html nor
// the bound-attribute scanners reach them: a template literal into innerHTML is
// the only sink they have, and every one of them interpolated an author-supplied
// URL straight into markup. This builds the same output through the DOM, where
// a value is data and cannot close an attribute.

const LESSON_FILE_PATH =
	'/api/method/lms.lms.doctype.course_lesson.course_lesson.serve_resource'

// A page uploaded to this site must not run with the reader's session. A PDF
// gets no sandbox: browsers refuse to open their PDF viewer inside one.
export const frameSandbox = (src: string): string | undefined => {
	let url: URL
	try {
		url = new URL(src, window.location.href)
	} catch {
		return ''
	}
	if (url.origin !== window.location.origin) return undefined
	const file =
		url.pathname === LESSON_FILE_PATH
			? url.searchParams.get('file_url') ?? ''
			: url.pathname
	return /^(\/private)?\/files\/.*\.pdf$/i.test(file)
		? undefined
		: 'allow-scripts allow-popups'
}

// Returns nothing when the URL fails the scheme allowlist, so the caller renders
// no frame at all — an <iframe src=""> resolves to the current page and would
// load the whole SPA inside itself.
export const embedFrame = (
	src: string | null | undefined,
	attrs: Record<string, string>,
	title?: string
): HTMLIFrameElement | undefined => {
	const href = safeUrl(src)
	if (!href) return undefined
	const frame = document.createElement('iframe')
	const sandbox = frameSandbox(href)
	if (sandbox !== undefined) frame.setAttribute('sandbox', sandbox)
	frame.setAttribute('src', href)
	if (title) frame.setAttribute('title', title)
	for (const [name, value] of Object.entries(attrs))
		frame.setAttribute(name, value)
	return frame
}
