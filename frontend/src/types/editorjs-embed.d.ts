// @editorjs/embed ships no type declarations. Declare only the surface the
// SafeEmbed subclass touches (see utils/safeEmbed.ts).
declare module '@editorjs/embed' {
	export interface EmbedData {
		service?: string
		source?: string
		embed?: string
		caption?: string
		width?: number
		height?: number
	}

	export interface EmbedService {
		regex: RegExp
		embedUrl: string
		html: string
		width?: number
		height?: number
		id?: (groups: string[]) => string
	}

	export interface EmbedOptions {
		data: EmbedData
		api: import('@editorjs/editorjs').API
		readOnly: boolean
		block?: import('@editorjs/editorjs').BlockAPI
	}

	export interface EmbedPasteEvent {
		detail: { key: string; data: string }
	}

	export default class Embed {
		constructor(options: EmbedOptions)
		api: import('@editorjs/editorjs').API
		element: HTMLElement | null
		get data(): EmbedData
		set data(data: EmbedData)
		render(): HTMLElement
		save(): EmbedData
		onPaste(event: EmbedPasteEvent): void
		static services: Record<string, EmbedService>
		static prepare(options: {
			config?: { services?: Record<string, unknown> }
		}): void
		static get pasteConfig(): { patterns: Record<string, RegExp> }
	}
}
