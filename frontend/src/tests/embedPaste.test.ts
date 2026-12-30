import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import Embed from '@editorjs/embed'
import type EditorJS from '@editorjs/editorjs'

const stores = vi.hoisted(() => ({
	settings: { data: null as null | Record<string, unknown> },
	warning: vi.fn(),
}))

vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: stores.settings }),
}))
vi.mock('frappe-ui', () => ({ toast: { warning: stores.warning } }))

import { getBuiltinEmbedData, listenForIframePaste } from '@/utils/embeds/paste'
import { embedServices, hasBuiltinEmbedUrl } from '@/utils/embeds/providers'

const CANVA_URL = 'https://www.canva.com/design/DAFxYz123AB/view?embed'
const CANVA_SNIPPET = `<div style="position: relative; width: 100%; height: 0; padding-top: 56.2500%;
 padding-bottom: 0; box-shadow: 0 2px 8px 0 rgba(63,69,81,0.16); margin-top: 1.6em; margin-bottom: 0.9em; overflow: hidden;
 border-radius: 8px; will-change: transform;">
  <iframe loading="lazy" style="position: absolute; width: 100%; height: 100%; top: 0; left: 0; border: none; padding: 0;margin: 0;"
    src="${CANVA_URL}" allowfullscreen="allowfullscreen" allow="fullscreen">
  </iframe>
</div>
<a href="https://www.canva.com/design/DAFxYz123AB/view?utm_content=DAFxYz123AB&amp;utm_campaign=designshare&amp;utm_medium=embeds&amp;utm_source=link" target="_blank" rel="noopener">Lesson slides</a> by Course Author`

const GENIALLY_URL = 'https://view.genial.ly/64f0a1b2c3d4e5f6a7b8c9d0'
const GENIALLY_SNIPPET = `<div style="width: 100%;"><div style="position: relative; padding-bottom: 56.25%; padding-top: 0; height: 0;"><iframe title="Lesson game" frameborder="0" width="1200px" height="675px" style="position: absolute; top: 0; left: 0; width: 100%; height: 100%;" src="${GENIALLY_URL}" type="text/html" allowscriptaccess="always" allowfullscreen="true" scrolling="yes" allownetworking="all"></iframe> </div> </div>`

const block = { id: 'block-1', name: 'markdown', isEmpty: true }
const blocks = {
	getById: vi.fn(() => block),
	getBlockIndex: vi.fn(() => 2),
	insert: vi.fn(),
}
const editor = { blocks } as unknown as EditorJS

let target: HTMLElement
let caption: HTMLInputElement
let reachedEditor: ReturnType<typeof vi.fn<(event: Event) => void>>

function paste(data: Record<string, string>, on: HTMLElement = target): Event {
	const event = new Event('paste', { bubbles: true, cancelable: true })
	Object.defineProperty(event, 'clipboardData', {
		value: { getData: (type: string) => data[type] ?? '' },
	})
	on.dispatchEvent(event)
	return event
}

const pasteText = (text: string) => paste({ 'text/plain': text })

beforeAll(() => {
	Embed.prepare({ config: { services: embedServices() } })
})

beforeEach(() => {
	vi.clearAllMocks()
	stores.settings.data = {
		embeds: {
			disabled_services: ['vimeo'],
			trusted_patterns: [
				'https://www.canva.com/design/*',
				'https://view.genial.ly/*',
			],
		},
	}
	Object.assign(block, { name: 'markdown', isEmpty: true })
	const holder = document.createElement('div')
	const blockElement = document.createElement('div')
	blockElement.className = 'ce-block'
	blockElement.dataset.id = block.id
	target = document.createElement('div')
	target.setAttribute('contenteditable', 'true')
	caption = document.createElement('input')
	blockElement.append(target)
	holder.append(blockElement, caption)
	reachedEditor = vi.fn<(event: Event) => void>()
	holder.addEventListener('paste', reachedEditor)
	listenForIframePaste(holder, () => editor)
})

describe('iframe code paste', () => {
	it.each([
		['Canva', CANVA_SNIPPET, CANVA_URL],
		['Genially', GENIALLY_SNIPPET, GENIALLY_URL],
	])('embeds a real %s snippet as trusted', (_name, snippet, url) => {
		const event = pasteText(snippet)
		expect(event.defaultPrevented).toBe(true)
		expect(reachedEditor).not.toHaveBeenCalled()
		expect(blocks.insert).toHaveBeenCalledWith(
			'embed',
			{ service: 'trusted', source: url, embed: url },
			undefined,
			2,
			true,
			true,
		)
	})

	it('checks the snippet shapes Editor.js cannot match', () => {
		expect(CANVA_SNIPPET.length).toBeGreaterThan(450)
		expect(CANVA_SNIPPET).toContain('\n')
		expect(CANVA_SNIPPET.trim().startsWith('<div')).toBe(true)
	})

	it('leaves a snippet nothing trusts to the editor', () => {
		const event = pasteText(
			CANVA_SNIPPET.replaceAll('www.canva.com', 'evil.example'),
		)
		expect(event.defaultPrevented).toBe(false)
		expect(reachedEditor).toHaveBeenCalled()
		expect(blocks.insert).not.toHaveBeenCalled()
	})

	it('leaves plain text to the editor', () => {
		pasteText('Just some words')
		expect(reachedEditor).toHaveBeenCalled()
		expect(blocks.insert).not.toHaveBeenCalled()
	})

	it('embeds built-in iframe code with the provider data', () => {
		block.isEmpty = false
		const source = 'https://www.youtube.com/embed/QhA4h6qD4wY'
		pasteText(`<div>\n<iframe width="560" src="${source}"></iframe>\n</div>`)
		expect(blocks.insert).toHaveBeenCalledWith(
			'embed',
			expect.objectContaining({
				service: 'youtube',
				source,
				embed: 'QhA4h6qD4wY',
			}),
			undefined,
			3,
			true,
			false,
		)
	})

	it('warns and keeps the link for a switched-off provider', () => {
		const embeds = { disabled_services: ['youtube'], trusted_patterns: [] }
		stores.settings.data = { embeds }
		const source = 'https://www.youtube.com/embed/QhA4h6qD4wY'
		pasteText(`<iframe src="${source}"></iframe>`)
		expect(stores.warning).toHaveBeenCalledWith('YouTube embeds are turned off')
		expect(blocks.insert).toHaveBeenCalledWith(
			'paragraph',
			{ text: source },
			undefined,
			2,
			true,
			true,
		)
	})
})

describe('iframe paste it leaves alone', () => {
	const youtube =
		'<iframe src="https://www.youtube.com/embed/QhA4h6qD4wY"></iframe>'

	it('keeps the text of a rich HTML paste that holds an iframe', () => {
		const event = paste({
			'text/html': `<p>Week one</p>${youtube}<p>Watch, then reply.</p>`,
			'text/plain': 'Week one\nWatch, then reply.',
		})
		expect(event.defaultPrevented).toBe(false)
		expect(reachedEditor).toHaveBeenCalled()
		expect(blocks.insert).not.toHaveBeenCalled()
	})

	it('keeps iframe code pasted into a code block', () => {
		block.name = 'codeBox'
		const event = pasteText(youtube)
		expect(event.defaultPrevented).toBe(false)
		expect(blocks.insert).not.toHaveBeenCalled()
	})

	it('keeps iframe code pasted into an input outside a block', () => {
		const event = paste({ 'text/plain': youtube }, caption)
		expect(event.defaultPrevented).toBe(false)
		expect(blocks.insert).not.toHaveBeenCalled()
	})
})

describe('getBuiltinEmbedData', () => {
	it.each([
		['codepen', 'https://codepen.io/octocat/pen/PNaGbb'],
		['github', 'https://gist.github.com/octocat/6cad326836d38bd3a7ae'],
		['vimeo', 'https://vimeo.com/123456789/abcdef1234'],
		['bunnyStream', 'https://iframe.mediadelivery.net/play/12345/abc-def-123'],
	])('builds a %s embed its provider prefix accepts', (service, source) => {
		const data = getBuiltinEmbedData(service, source)
		expect(data).toMatchObject({ service, source })
		expect(hasBuiltinEmbedUrl(service, data.embed)).toBe(true)
	})

	it('keeps the Vimeo hash', () => {
		const data = getBuiltinEmbedData('vimeo', 'https://vimeo.com/1/abc')
		expect(data.embed).toBe('https://player.vimeo.com/video/1?h=abc')
	})
})
