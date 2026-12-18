import { escapeHTML } from '@/utils/format'

export type EmbedCategory = 'Video' | 'Documents' | 'Code'

interface EmbedServiceDefinition {
	regex: RegExp
	embedUrl: string
	html: string
	id?: (groups: string[]) => string
}

export interface EmbedProvider {
	key: string
	label: string
	icon: string
	category: EmbedCategory
	isTrackedVideo: boolean
	// Editor.js built-ins (codepen, github) use the plugin's own definition.
	service: true | EmbedServiceDefinition
	// Paste detection for the built-ins whose definition lives in Editor.js.
	pasteRegex?: RegExp
	// Another key for the same site, switched on and off with it in Settings.
	sharesSwitchWith?: string
}

interface FrameOptions {
	height: 'video' | string
	bordered?: boolean
	sandbox?: string
}

const REMOTE_ID = '<%= remote_id %>'
const PLYR_FRAME = (provider: string) =>
	`<div class="video-player" data-plyr-provider="${provider}"></div>`

// The embed tool parses these html strings, so the translated title is escaped.
export function frameHtml(title: string, options: FrameOptions): string {
	const size =
		options.height === 'video'
			? 'aspect-ratio: 16 / 9; width: 100%;'
			: `width: 100%; height: ${options.height};`
	const border = options.bordered
		? ' border: 1px solid var(--outline-gray-2); border-radius: 12px;'
		: ''
	const sandbox = options.sandbox ? ` sandbox="${options.sandbox}"` : ''
	return `<iframe title="${escapeHTML(title)}" style="${size}${border}"${sandbox} frameborder="0" allowfullscreen></iframe>`
}

// Built per call so titles are translated when the editor is created.
function createProviders(): EmbedProvider[] {
	const slidesFrame = frameHtml(__('Google Slides embed'), {
		height: '30rem',
		bordered: true,
	})
	const documentFrame = (title: string) =>
		frameHtml(title, { height: '40rem', bordered: true })

	return [
		{
			key: 'youtube',
			label: __('YouTube'),
			icon: 'lucide-square-play',
			category: 'Video',
			isTrackedVideo: true,
			service: {
				regex:
					/^(?:https?:\/\/)?(?:www\.)?(?:(?:youtu\.be\/)|(?:youtube\.com)\/(?:v\/|u\/\w\/|embed\/|watch))(?:(?:\?v=)?([^#&?=]*))?((?:[?&]\w*=\w*)*)$/,
				embedUrl: REMOTE_ID,
				html: PLYR_FRAME('youtube'),
				id: ([id]) => id,
			},
		},
		{
			key: 'vimeo',
			label: __('Vimeo'),
			icon: 'lucide-video',
			category: 'Video',
			isTrackedVideo: true,
			service: {
				regex:
					/^(?:http[s]?:\/\/)?(?:www\.)?vimeo\.com\/(\d+)(?:\/([a-zA-Z0-9]+))?(?:\?[^\s]*)?$/,
				embedUrl: `https://player.vimeo.com/video/${REMOTE_ID}`,
				html: PLYR_FRAME('vimeo'),
				id: ([id, hash]) => (hash ? `${id}?h=${hash}` : id),
			},
		},
		{
			key: 'cloudflareStream',
			label: __('Cloudflare Stream'),
			icon: 'lucide-cloud',
			category: 'Video',
			isTrackedVideo: true,
			service: {
				regex:
					/^https:\/\/customer-[a-z0-9]+\.cloudflarestream\.com\/([a-f0-9]{32})\/watch$/,
				embedUrl: `https://iframe.videodelivery.net/${REMOTE_ID}`,
				html: frameHtml(__('Cloudflare Stream embed'), { height: 'video' }),
			},
		},
		{
			key: 'bunnyStream',
			label: __('Bunny Stream'),
			icon: 'lucide-video',
			category: 'Video',
			isTrackedVideo: true,
			service: {
				regex:
					/^https:\/\/(?:iframe\.mediadelivery\.net|video\.bunnycdn\.com|player\.mediadelivery\.net)\/play\/([a-zA-Z0-9]+\/[a-zA-Z0-9-]+)$/,
				embedUrl: `https://player.mediadelivery.net/embed/${REMOTE_ID}`,
				html: frameHtml(__('Bunny Stream embed'), { height: 'video' }),
			},
		},
		{
			key: 'codepen',
			label: __('CodePen'),
			icon: 'lucide-code-xml',
			category: 'Code',
			isTrackedVideo: false,
			service: true,
			pasteRegex: /https?:\/\/codepen\.io\/([^\/?&]*)\/pen\/([^\/?&]*)/,
		},
		{
			key: 'aparat',
			label: __('Aparat'),
			icon: 'lucide-video',
			category: 'Video',
			isTrackedVideo: false,
			service: {
				regex: /^(?:http[s]?:\/\/)?(?:www.)?aparat\.com\/v\/([^\/\?\&]+)\/?$/,
				embedUrl: `https://www.aparat.com/video/video/embed/videohash/${REMOTE_ID}/vt/frame`,
				html: frameHtml(__('Aparat embed'), { height: 'video' }),
			},
		},
		{
			key: 'github',
			label: __('GitHub Gist'),
			icon: 'lucide-file-code',
			category: 'Code',
			isTrackedVideo: false,
			service: true,
			pasteRegex: /https?:\/\/gist\.github\.com\/([^\/?&]*)\/([^\/?&]*)/,
		},
		{
			key: 'slides',
			label: __('Google Slides'),
			icon: 'lucide-presentation',
			category: 'Documents',
			isTrackedVideo: false,
			service: {
				regex:
					/^https:\/\/docs\.google\.com\/presentation\/d\/([A-Za-z0-9_-]+)\/pub$/,
				embedUrl: `https://docs.google.com/presentation/d/${REMOTE_ID}/embed`,
				html: slidesFrame,
			},
		},
		{
			key: 'drive',
			label: __('Google Drive'),
			icon: 'lucide-hard-drive',
			category: 'Documents',
			isTrackedVideo: false,
			service: {
				regex:
					/^https:\/\/drive\.google\.com\/file\/d\/([A-Za-z0-9_-]+)\/view(\?.+)?$/,
				embedUrl: `https://drive.google.com/file/d/${REMOTE_ID}/preview`,
				html: frameHtml(__('Google Drive embed'), {
					height: '30rem',
					bordered: true,
				}),
			},
		},
		{
			key: 'docsPublic',
			label: __('Google Docs'),
			icon: 'lucide-file-text',
			category: 'Documents',
			isTrackedVideo: false,
			service: {
				regex:
					/^https:\/\/docs\.google\.com\/document\/d\/([A-Za-z0-9_-]+)\/edit(\?.+)?$/,
				embedUrl: `https://docs.google.com/document/d/${REMOTE_ID}/preview`,
				html: documentFrame(__('Google Docs embed')),
			},
		},
		{
			key: 'sheetsPublic',
			label: __('Google Sheets'),
			icon: 'lucide-table',
			category: 'Documents',
			isTrackedVideo: false,
			service: {
				regex:
					/^https:\/\/docs\.google\.com\/spreadsheets\/d\/([A-Za-z0-9_-]+)\/edit(\?.+)?$/,
				embedUrl: `https://docs.google.com/spreadsheets/d/${REMOTE_ID}/preview`,
				html: documentFrame(__('Google Sheets embed')),
			},
		},
		{
			key: 'slidesPublic',
			label: __('Google Slides'),
			sharesSwitchWith: 'slides',
			icon: 'lucide-presentation',
			category: 'Documents',
			isTrackedVideo: false,
			service: {
				regex:
					/^https:\/\/docs\.google\.com\/presentation\/d\/([A-Za-z0-9_-]+)\/edit(\?.+)?$/,
				embedUrl: `https://docs.google.com/presentation/d/${REMOTE_ID}/embed`,
				html: slidesFrame,
			},
		},
		{
			key: 'codesandbox',
			label: __('CodeSandbox'),
			icon: 'lucide-code',
			category: 'Code',
			isTrackedVideo: false,
			service: {
				regex:
					/^https:\/\/codesandbox\.io\/(?:(?:p\/(?:sandbox|devbox)\/)|(?:embed\/)|(?:s\/))?([A-Za-z0-9_-]+)(?:[\/\?].*)?$/,
				embedUrl: `https://codesandbox.io/embed/${REMOTE_ID}?view=editor+%2B+preview&module=%2Findex.html`,
				html: frameHtml(__('CodeSandbox embed'), {
					height: '500px',
					sandbox:
						'allow-modals allow-forms allow-popups allow-scripts allow-same-origin',
				}),
			},
		},
	]
}

export const BUILTIN_PROVIDERS = createProviders()

// Where a built-in's stored embed may point; mirrors lms/lms/embeds.py.
export const BUILTIN_EMBED_PREFIXES: Record<string, string[]> = {
	youtube: [
		'https://www.youtube.com/',
		'https://youtube.com/',
		'https://youtu.be/',
		'https://www.youtube-nocookie.com/',
	],
	vimeo: ['https://player.vimeo.com/', 'https://vimeo.com/'],
	cloudflareStream: ['https://iframe.videodelivery.net/'],
	bunnyStream: [
		'https://player.mediadelivery.net/',
		'https://iframe.mediadelivery.net/',
	],
	codepen: ['https://codepen.io/'],
	aparat: ['https://www.aparat.com/'],
	github: ['data:text/html;charset=utf-8,'],
	slides: ['https://docs.google.com/'],
	drive: ['https://drive.google.com/'],
	docsPublic: ['https://docs.google.com/'],
	sheetsPublic: ['https://docs.google.com/'],
	slidesPublic: ['https://docs.google.com/'],
	codesandbox: ['https://codesandbox.io/'],
}

export const YOUTUBE_VIDEO_ID = /^[A-Za-z0-9_-]+$/

/** A built-in block's embed must point at its provider; YouTube may store a bare video id. */
export function hasBuiltinEmbedUrl(service: string, embed: unknown): boolean {
	if (typeof embed !== 'string') return false
	if (service === 'youtube' && YOUTUBE_VIDEO_ID.test(embed)) return true
	const prefixes = BUILTIN_EMBED_PREFIXES[service] ?? []
	return prefixes.some((prefix) => embed.startsWith(prefix))
}

// Disabled keys stay in the map so existing blocks still render.
export function embedServices(): Record<string, EmbedProvider['service']> {
	return Object.fromEntries(
		createProviders().map((provider) => [provider.key, provider.service]),
	)
}
