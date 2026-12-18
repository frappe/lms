import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

const stores = vi.hoisted(() => ({
	settings: {
		data: null as null | Record<string, unknown>,
		loading: false,
		promise: null as null | Promise<unknown>,
		reload: vi.fn(),
	},
	user: { data: null as null | { is_moderator?: boolean } },
	warning: vi.fn(),
}))

vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: stores.settings }),
}))
vi.mock('@/stores/user', () => ({
	usersStore: () => ({ userResource: stores.user }),
}))
vi.mock('frappe-ui', () => ({ toast: { warning: stores.warning } }))

import { SafeEmbed, isSafeEmbedSource } from '../utils/safeEmbed'
import { loadEmbedConfig } from '../utils/embeds/config'
import { escapeHTML } from '../utils/format'

const TRUSTED_SANDBOX =
	'allow-scripts allow-same-origin allow-popups allow-forms allow-presentation'

const blocks = {
	getBlockIndex: vi.fn(() => 3),
	insert: vi.fn(),
}

const api = {
	styles: { block: 'cdx-block', input: 'cdx-input' },
	i18n: { t: (text: string) => text },
	blocks,
}

type Data = { service?: string; source?: string; embed?: string; caption?: string }

const createTool = (data: Data = {}): SafeEmbed =>
	new SafeEmbed({
		data,
		api,
		readOnly: true,
		block: { id: 'block-1' },
	} as unknown as ConstructorParameters<typeof SafeEmbed>[0])

const render = (service: string, embed: unknown, source = 'x'): HTMLElement =>
	createTool({ service, source, embed: embed as string }).render()

const setEmbeds = (embeds?: {
	disabled_services: string[]
	trusted_patterns: string[]
}) => {
	stores.settings.data = embeds ? { embeds } : null
}

const paste = (tool: SafeEmbed, key: string, data: string) =>
	tool.onPaste({ detail: { key, data } })

beforeAll(() => {
	SafeEmbed.prepare({
		config: {
			services: {
				drive: {
					regex: /^https:\/\/drive\.google\.com\/file\/d\/([\w-]+)\/view$/,
					embedUrl: 'https://drive.google.com/file/d/<%= remote_id %>/preview',
					html: '<iframe></iframe>',
				},
				youtube: {
					regex: /^https:\/\/(?:youtu\.be|www\.youtube\.com\/embed)\/([\w-]+)$/,
					embedUrl: '<%= remote_id %>',
					html: '<div class="video-player"></div>',
				},
				vimeo: {
					regex: /^https:\/\/vimeo\.com\/(\d+)$/,
					embedUrl: 'https://player.vimeo.com/video/<%= remote_id %>',
					html: '<iframe></iframe>',
				},
			},
		},
	})
})

beforeEach(() => {
	setEmbeds({
		disabled_services: ['vimeo'],
		trusted_patterns: ['https://view.genial.ly/*'],
	})
	stores.user.data = null
	vi.clearAllMocks()
})

describe('SafeEmbed', () => {
	it('frames an external https URL', () => {
		const url = 'https://drive.google.com/file/d/1A2B/preview'
		expect(render('drive', url).querySelector('iframe')?.src).toBe(url)
	})

	it('renders no iframe for a stored source that is not an external URL', () => {
		const host = window.location.host
		for (const embed of [
			'javascript:alert(document.domain)//x',
			'JaVaScRiPt:alert(1)',
			' javascript:alert(1)',
			'java\tscript:alert(1)',
			'javascript&colon;alert(1)',
			'data:text/html,%3Cscript%3Ealert(1)%3C/script%3E',
			'https:\t//evil.example',
			'/files/page.html',
			'//evil.example/x',
			`https://${host}/files/page.html`,
			`https://${host}\\@evil.example/x`,
			'',
			undefined,
		]) {
			const el = render('drive', embed)
			expect(el.querySelector('iframe'), String(embed)).toBeNull()
		}
	})

	it('keeps a bare YouTube video id', () => {
		expect(isSafeEmbedSource('youtube', 'QhA4h6qD4wY')).toBe(true)
		expect(
			render('youtube', 'QhA4h6qD4wY').querySelector('.video-player')
		).not.toBeNull()
		expect(isSafeEmbedSource('drive', 'QhA4h6qD4wY')).toBe(false)
		expect(isSafeEmbedSource('youtube', 'javascript:alert(1)')).toBe(false)
	})
})

describe('SafeEmbed render gate', () => {
	it('shows a placeholder for a switched-off provider', () => {
		const element = render('vimeo', 'https://player.vimeo.com/video/1')
		expect(element.classList.contains('embed-tool--off')).toBe(true)
		expect(element.textContent).toContain('This embed is turned off')
		expect(element.querySelector('iframe')).toBeNull()
	})

	it('frames a trusted embed with the locked-down attributes', () => {
		const url = 'https://view.genial.ly/abc'
		const iframe = render('trusted', url).querySelector('iframe')
		expect(iframe?.src).toBe(url)
		expect(iframe?.getAttribute('sandbox')).toBe(TRUSTED_SANDBOX)
		expect(iframe?.getAttribute('referrerpolicy')).toBe(
			'strict-origin-when-cross-origin'
		)
		expect(iframe?.getAttribute('loading')).toBe('lazy')
		expect(iframe?.hasAttribute('allowfullscreen')).toBe(true)
	})

	it('shows a placeholder for a built-in key pointing at another host', () => {
		const element = render('drive', 'https://evil.example/x')
		expect(element.classList.contains('embed-tool--off')).toBe(true)
		expect(element.querySelector('iframe')).toBeNull()
	})

	it('shows a placeholder for a trusted embed no pattern covers', () => {
		const element = render('trusted', 'https://evil.example/abc')
		expect(element.classList.contains('embed-tool--off')).toBe(true)
		expect(element.querySelector('iframe')).toBeNull()
	})

	it('links the source and settings hint for moderators only', () => {
		const source = 'https://vimeo.com/1'
		const embed = 'https://player.vimeo.com/video/1'
		expect(render('vimeo', embed, source).querySelector('a')).toBeNull()

		stores.user.data = { is_moderator: true }
		const element = render('vimeo', embed, source)
		const link = element.querySelector('a')
		expect(link?.href).toBe(source)
		expect(link?.rel).toBe('noopener noreferrer')
		expect(link?.target).toBe('_blank')
		expect(element.textContent).toContain(
			'Turn it on in Settings > Lesson embeds'
		)
	})

	it('keeps the caption of a switched-off embed', () => {
		const tool = createTool({
			service: 'vimeo',
			source: 'https://vimeo.com/1',
			embed: 'https://player.vimeo.com/video/1',
			caption: 'Intro',
		})
		tool.render()
		expect(tool.save().caption).toBe('Intro')
	})

	it('renders built-ins and holds back trusted embeds without settings', () => {
		setEmbeds()
		expect(
			render('youtube', 'QhA4h6qD4wY').querySelector('.video-player')
		).not.toBeNull()
		expect(
			render('trusted', 'https://view.genial.ly/abc').classList.contains(
				'embed-tool--off'
			)
		).toBe(true)
	})
})

describe('SafeEmbed paste', () => {
	const patterns = () =>
		(SafeEmbed.pasteConfig as { patterns: Record<string, RegExp> }).patterns

	it('detects trusted links and iframe code', () => {
		expect(patterns().trusted.exec('https://view.genial.ly/abc')?.[1]).toBe(
			'https://view.genial.ly/abc'
		)
		expect(patterns().trusted.exec('https://evil.example/abc')).toBeNull()
		expect(
			patterns().trustedIframe.test('<iframe src="https://x.example"></iframe>')
		).toBe(true)
	})

	it('does not treat inline text mentioning <iframe> as a snippet', () => {
		for (const text of [
			'use the <iframe> tag',
			'Embed with <iframe src="https://x.example"></iframe> here',
			'<iframe> is how sites embed',
		])
			expect(patterns().trustedIframe.test(text), text).toBe(false)
	})

	it('stores the src of pasted trusted iframe code as its source', () => {
		const tool = createTool()
		const url = 'https://view.genial.ly/abc'
		paste(tool, 'trustedIframe', `<div><iframe src="${url}"></iframe></div>`)
		expect(tool.save()).toMatchObject({
			service: 'trusted',
			source: url,
			embed: url,
		})
	})

	it('stores a pasted trusted link', () => {
		const tool = createTool()
		const url = 'https://view.genial.ly/abc'
		paste(tool, 'trusted', url)
		expect(tool.save()).toMatchObject({
			service: 'trusted',
			source: url,
			embed: url,
		})
	})

	it('embeds iframe code of a built-in provider with that provider', () => {
		const tool = createTool()
		paste(
			tool,
			'trustedIframe',
			'<iframe src="https://www.youtube.com/embed/abc"></iframe>'
		)
		expect(tool.save()).toMatchObject({ service: 'youtube', embed: 'abc' })
	})

	it('turns a switched-off provider link into a paragraph', () => {
		const url = 'https://vimeo.com/123'
		paste(createTool(), 'vimeo', url)
		expect(stores.warning).toHaveBeenCalledWith('Vimeo embeds are turned off')
		expect(blocks.getBlockIndex).toHaveBeenCalledWith('block-1')
		expect(blocks.insert).toHaveBeenCalledWith(
			'paragraph',
			{ text: url },
			undefined,
			3,
			true,
			true
		)
	})

	it('turns iframe code nothing trusts into a paragraph with its link', () => {
		const url = 'https://evil.example/a?b=1'
		paste(createTool(), 'trustedIframe', `<iframe src="${url}"></iframe>`)
		expect(stores.warning).not.toHaveBeenCalled()
		expect(blocks.insert).toHaveBeenCalledWith(
			'paragraph',
			{ text: escapeHTML(url) },
			undefined,
			3,
			true,
			true
		)
	})
})

describe('loadEmbedConfig', () => {
	it('waits for settings that are still loading', async () => {
		setEmbeds()
		stores.settings.promise = Promise.resolve().then(() => {
			setEmbeds({ disabled_services: ['youtube'], trusted_patterns: [] })
		})
		expect(await loadEmbedConfig()).toEqual({
			disabled_services: ['youtube'],
			trusted_patterns: [],
		})
		stores.settings.promise = null
	})

	it('waits for the fresh fetch when cached settings are showing', async () => {
		setEmbeds({ disabled_services: [], trusted_patterns: [] })
		stores.settings.loading = true
		stores.settings.promise = Promise.resolve().then(() => {
			setEmbeds({ disabled_services: ['vimeo'], trusted_patterns: [] })
		})
		expect(await loadEmbedConfig()).toEqual({
			disabled_services: ['vimeo'],
			trusted_patterns: [],
		})
		stores.settings.loading = false
		stores.settings.promise = null
	})

	it('does not hang when the fresh fetch fails over cached settings', async () => {
		setEmbeds({ disabled_services: ['vimeo'], trusted_patterns: [] })
		stores.settings.loading = true
		stores.settings.promise = Promise.reject(new Error('offline'))
		expect(await loadEmbedConfig()).toEqual({
			disabled_services: ['vimeo'],
			trusted_patterns: [],
		})
		stores.settings.loading = false
		stores.settings.promise = null
	})

	it('falls back to defaults when settings fail to load', async () => {
		setEmbeds()
		stores.settings.promise = Promise.reject(new Error('offline'))
		expect(await loadEmbedConfig()).toEqual({
			disabled_services: [],
			trusted_patterns: [],
		})
		stores.settings.promise = null
	})
})
