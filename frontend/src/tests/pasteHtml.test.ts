import { describe, it, expect, vi, beforeEach } from 'vitest'
import { Markdown } from '@/utils/markdownParser'

// The Markdown block's constructor calls the Frappe `__` translation global,
// which src/global.d.ts already declares ambiently.
globalThis.__ = (text: string) => text

type Block = { type: string; data: any }

function newBlock() {
	// api is only touched by paste *insertion*, not by the pure HTML->blocks
	// parser, so a bare stub is enough for parser-level unit tests.
	return new Markdown({
		data: {},
		api: {
			blocks: {
				getCurrentBlockIndex: () => 0,
				insert: vi.fn(),
				delete: vi.fn(),
			},
			caret: { setToBlock: vi.fn() },
		},
		readOnly: false,
		config: {},
	}) as any
}

function parse(html: string): Block[] {
	return newBlock()._parsePastedHTMLToBlocks(html)
}

describe('inline Markdown formatting', () => {
	it.each([
		['2*3*4 and CO~2~', '2*3*4 and CO<sub>2</sub>'],
		['x^2^ and x<sup>2</sup>', 'x<sup>2</sup> and x<sup>2</sup>'],
		[
			'`**text**` ~~old~~',
			'<code class="inline-code">**text**</code> <s>old</s>',
		],
		[String.raw`\~~hello~~`, '~~hello~~'],
	])(
		'pastes %s at the selection and preserves surrounding text',
		(input, expected) => {
			const block = newBlock()
			const wrapper = block.render()
			document.body.append(wrapper)
			const selection = window.getSelection()!
			try {
				wrapper.textContent = 'Before replace after'
				selection.setBaseAndExtent(
					wrapper.firstChild,
					7,
					wrapper.firstChild,
					14
				)
				const paste = new Event('paste', { bubbles: true, cancelable: true })
				Object.defineProperty(paste, 'clipboardData', {
					value: {
						getData: (type: string) => (type === 'text/plain' ? input : ''),
					},
				})

				wrapper.dispatchEvent(paste)

				expect(paste.defaultPrevented).toBe(true)
				expect(block.save(wrapper).text).toBe('Before ' + expected + ' after')
				expect(selection.isCollapsed).toBe(true)
			} finally {
				selection.removeAllRanges()
				wrapper.remove()
			}
		}
	)

	it('keeps Markdown delimiters in link destinations', () => {
		const block = newBlock()
		expect(block._parseInlineMarkdown('[*link*](/~a~/~~b~~)')).toBe(
			'<a href="/~a~/~~b~~"><i>link</i></a>'
		)
	})

	it.each([
		['*hello*', '<i>hello</i>'],
		['**hello**', '<b>hello</b>'],
		['def f(*args, **kwargs) and 2*3*4', 'def f(*args, **kwargs) and 2*3*4'],
		['call _get_value() now', 'call _get_value() now'],
		['~~hello~~', '<s>hello</s>'],
		['H~2~', 'H<sub>2</sub>'],
		['<a href="/courses">Courses</a>', '<a href="/courses">Courses</a>'],
		[
			'<a href="//example.com">Example</a>',
			'&lt;a href="//example.com"&gt;Example&lt;/a&gt;',
		],
		['`*text*`', '<code class="inline-code">*text*</code>'],
		['H<sub>2</sub>', 'H<sub>2</sub>'],
		['x^2^', 'x<sup>2</sup>'],
		['x<sup>2</sup>', 'x<sup>2</sup>'],
		[String.raw`\~~hello~~`, '~~hello~~'],
	])('saves %s after typing the closing character', (input, expected) => {
		const block = newBlock()
		const wrapper = block.render()
		document.body.append(wrapper)
		try {
			const selection = window.getSelection()!
			wrapper.append(document.createTextNode(''))
			selection.collapse(wrapper.firstChild, 0)
			for (const character of input) {
				const node = selection.anchorNode as Text
				const offset = selection.anchorOffset
				node.insertData(offset, character)
				selection.collapse(node, offset + character.length)
				wrapper.dispatchEvent(
					new InputEvent('input', { inputType: 'insertText', data: character })
				)
			}
			expect(block.save(wrapper).text).toBe(expected)
		} finally {
			window.getSelection()!.removeAllRanges()
			wrapper.remove()
		}
	})
})

describe('IME input after typed formatting', () => {
	it('keeps the caret node while composing and saves the composed text', () => {
		const block = newBlock()
		const wrapper = block.render()
		document.body.append(wrapper)
		const selection = window.getSelection()!
		try {
			wrapper.append(document.createTextNode(''))
			selection.collapse(wrapper.firstChild, 0)
			for (const character of 'H~2~') {
				const node = selection.anchorNode as Text
				const offset = selection.anchorOffset
				node.insertData(offset, character)
				selection.collapse(node, offset + 1)
				wrapper.dispatchEvent(
					new InputEvent('input', { inputType: 'insertText', data: character })
				)
			}
			const caret = selection.anchorNode as Text
			caret.insertData(selection.anchorOffset, 'あ')
			wrapper.dispatchEvent(
				new InputEvent('input', {
					inputType: 'insertCompositionText',
					data: 'あ',
					isComposing: true,
				})
			)
			expect(caret.isConnected).toBe(true)
			expect(block.save(wrapper).text).toBe('H<sub>2</sub>あ')

			wrapper.dispatchEvent(new CompositionEvent('compositionend', { data: 'あ' }))
			expect(wrapper.querySelector('[data-markdown-caret]')).toBeNull()
			expect(block.save(wrapper).text).toBe('H<sub>2</sub>あ')
		} finally {
			selection.removeAllRanges()
			wrapper.remove()
		}
	})
})

describe('_parsePastedHTMLToBlocks: inline formatting', () => {
	it('preserves bold, italic and inline code inside a paragraph', () => {
		const blocks = parse(
			'<p>Plain <b>bold</b> and <i>italic</i> and <code>code()</code>.</p>'
		)
		expect(blocks).toHaveLength(1)
		expect(blocks[0].type).toBe('paragraph')
		expect(blocks[0].data.text).toContain('<b>bold</b>')
		expect(blocks[0].data.text).toContain('<i>italic</i>')
		expect(blocks[0].data.text).toContain('code()')
	})

	it('normalizes strong/em/del to the editor’s inline tags', () => {
		const blocks = parse('<p><strong>a</strong><em>b</em><del>c</del></p>')
		expect(blocks[0].data.text).toBe('<b>a</b><i>b</i><s>c</s>')
	})

	it('keeps safe links and drops the tag (keeping text) for unsafe hrefs', () => {
		const ok = parse('<p><a href="https://x.io/y">link</a></p>')
		expect(ok[0].data.text).toBe('<a href="https://x.io/y">link</a>')

		const bad = parse('<p><a href="javascript:alert(1)">x</a></p>')
		expect(bad[0].data.text).toBe('x')
		expect(bad[0].data.text).not.toContain('javascript')
	})

	it('drops protocol-relative links but keeps a same-site path', () => {
		const evil = parse('<p><a href="//evil.com/x">x</a></p>')
		expect(evil[0].data.text).toBe('x')
		expect(evil[0].data.text).not.toContain('evil.com')

		const local = parse('<p><a href="/courses/1">c</a></p>')
		expect(local[0].data.text).toBe('<a href="/courses/1">c</a>')
	})

	it('strips presentational wrappers (span/font/color) but keeps their text', () => {
		const blocks = parse(
			'<p><span style="color:red">red</span> <font color="blue">blue</font></p>'
		)
		expect(blocks[0].data.text).toBe('red blue')
		expect(blocks[0].data.text).not.toContain('style')
		expect(blocks[0].data.text).not.toContain('color')
	})

	it('escapes raw angle brackets in text content', () => {
		const blocks = parse('<p>1 &lt; 2 &amp; 3 &gt; 0</p>')
		expect(blocks[0].data.text).toBe('1 &lt; 2 &amp; 3 &gt; 0')
	})
})

describe('_parsePastedHTMLToBlocks: block structure', () => {
	it('maps h1..h6 to header blocks with the right level and inline text', () => {
		const blocks = parse('<h2>Title <b>here</b></h2>')
		expect(blocks[0]).toMatchObject({ type: 'header' })
		expect(blocks[0].data.level).toBe(2)
		expect(blocks[0].data.text).toBe('Title <b>here</b>')
	})

	it('preserves nested lists with inline formatting', () => {
		const blocks = parse(
			'<ul><li>one <b>bold</b><ul><li>nested</li></ul></li><li>two</li></ul>'
		)
		expect(blocks[0].type).toBe('list')
		expect(blocks[0].data.style).toBe('unordered')
		const [first, second] = blocks[0].data.items
		expect(first.content).toBe('one <b>bold</b>')
		expect(first.items).toHaveLength(1)
		expect(first.items[0].content).toBe('nested')
		expect(second.content).toBe('two')
	})

	it('emits images inside list items as image blocks after the list', () => {
		const blocks = parse(
			'<ul><li>one <img src="https://cdn.x/i.png" alt="cat"></li><li>two</li></ul>'
		)
		expect(blocks.map((b) => b.type)).toEqual(['list', 'image'])
		expect(blocks[0].data.items.map((i) => i.content)).toEqual(['one ', 'two'])
		expect(blocks[1].data.url).toBe('https://cdn.x/i.png')
		expect(blocks[1].data.caption).toBe('cat')
	})

	it('drops image-only list items instead of leaving blank bullets', () => {
		const blocks = parse(
			'<ul><li><img src="https://cdn.x/a.png"></li><li>text</li></ul>'
		)
		expect(blocks.map((b) => b.type)).toEqual(['list', 'image'])
		expect(blocks[0].data.items.map((i) => i.content)).toEqual(['text'])

		const imageOnly = parse('<ul><li><img src="https://cdn.x/a.png"></li></ul>')
		expect(imageOnly.map((b) => b.type)).toEqual(['image'])
	})

	it('hoists nested items when an unordered image-only item has children', () => {
		const blocks = parse(
			'<ul><li><img src="https://cdn.x/a.png"><ul><li>nested</li></ul></li></ul>'
		)
		expect(blocks.map((b) => b.type)).toEqual(['list', 'image'])
		expect(blocks[0].data.items).toEqual([{ content: 'nested', items: [] }])
	})

	it('keeps image-only items in ordered lists so steps are not renumbered', () => {
		const blocks = parse(
			'<ol><li>Step 1</li><li><img src="https://cdn.x/a.png"></li><li>Step 3</li></ol>'
		)
		expect(blocks.map((b) => b.type)).toEqual(['list', 'image'])
		expect(blocks[0].data.items.map((i) => i.content)).toEqual([
			'Step 1',
			'',
			'Step 3',
		])
	})

	it('converts a table (with th header row) to a table block', () => {
		const blocks = parse(
			'<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>'
		)
		expect(blocks[0].type).toBe('table')
		expect(blocks[0].data.withHeadings).toBe(true)
		expect(blocks[0].data.content).toEqual([
			['A', 'B'],
			['1', '2'],
		])
	})

	it('extracts https and base64 images into image blocks', () => {
		const https = parse('<p><img src="https://cdn.x/i.png" alt="cat"></p>')
		expect(https[0]).toMatchObject({ type: 'image' })
		expect(https[0].data.url).toBe('https://cdn.x/i.png')
		expect(https[0].data.caption).toBe('cat')

		const data = parse(
			'<figure><img src="data:image/png;base64,AAAA"></figure>'
		)
		expect(data[0].type).toBe('image')
		expect(data[0].data.url).toBe('data:image/png;base64,AAAA')
	})

	it('drops images with unsafe or protocol-relative src', () => {
		expect(
			parse('<p><img src="javascript:alert(1)"></p>').filter(
				(b) => b.type === 'image'
			)
		).toHaveLength(0)
		expect(
			parse('<p><img src="//evil.com/x.png"></p>').filter(
				(b) => b.type === 'image'
			)
		).toHaveLength(0)
	})

	it('does not duplicate rows or text from a nested table', () => {
		const blocks = parse(
			'<table><tr><td>outer<table><tr><td>inner</td></tr></table></td><td>B</td></tr></table>'
		)
		const tables = blocks.filter((b) => b.type === 'table')
		expect(tables).toHaveLength(1)
		// Only the outer table's single row, with its two direct cells.
		expect(tables[0].data.content).toHaveLength(1)
		expect(tables[0].data.content[0]).toHaveLength(2)
		expect(tables[0].data.content[0][1]).toBe('B')
		// The inner text appears once (folded into the parent cell), not as an
		// extra row.
		const innerCount = (tables[0].data.content[0][0].match(/inner/g) || [])
			.length
		expect(innerCount).toBe(1)
	})

	it('recurses through wrapper divs/sections and preserves order', () => {
		const blocks = parse(
			'<div><h3>Head</h3><div><p>para</p></div><ul><li>item</li></ul></div>'
		)
		expect(blocks.map((b) => b.type)).toEqual(['header', 'paragraph', 'list'])
	})

	it('keeps a PRE block as code (angle brackets escaped)', () => {
		const blocks = parse('<pre>let x = 1 &lt; 2</pre>')
		expect(blocks[0].type).toBe('codeBox')
		expect(blocks[0].data.code).toContain('let x')
		expect(blocks[0].data.code).toContain('&lt;')
	})

	it('ignores blank/whitespace-only paragraphs', () => {
		const blocks = parse('<p>real</p><p></p><p>&nbsp;</p>')
		expect(blocks).toHaveLength(1)
		expect(blocks[0].data.text).toBe('real')
	})
})

describe('_onNativePaste: routing', () => {
	function fakeEvent(data: Record<string, string>) {
		return {
			clipboardData: { getData: (t: string) => data[t] || '' },
			preventDefault: vi.fn(),
			stopPropagation: vi.fn(),
			stopImmediatePropagation: vi.fn(),
		} as any
	}

	let block: any
	beforeEach(() => {
		block = newBlock()
		block._insertBlocks = vi.fn()
		block._insertMarkdownAsBlocks = vi.fn()
		block._pasteInlineMarkdown = vi.fn()
	})

	it.each([
		[{ 'text/plain': 'Para **one**\n\nPara two' }],
		[{ 'text/plain': 'CO~2~', 'text/html': '<span>CO<sub>2</sub></span>' }],
	])('leaves multi-line or rich inline pastes to EditorJS', (data) => {
		const e = fakeEvent(data)
		block._onNativePaste(e)
		expect(block._pasteInlineMarkdown).not.toHaveBeenCalled()
		expect(e.preventDefault).not.toHaveBeenCalled()
	})

	it('formats one plain line, without its trailing newline', () => {
		const e = fakeEvent({ 'text/plain': 'CO~2~\n' })
		block._onNativePaste(e)
		expect(block._pasteInlineMarkdown).toHaveBeenCalledWith(e, 'CO~2~')
	})

	it('takes over rich HTML pastes and inserts parsed blocks', () => {
		const e = fakeEvent({
			'text/html':
				'<h1>T</h1><p><b>x</b></p><table><tr><td>c</td></tr></table>',
			'text/plain': 'T x c',
		})
		block._onNativePaste(e)
		expect(e.preventDefault).toHaveBeenCalled()
		expect(block._insertBlocks).toHaveBeenCalledTimes(1)
		const inserted = block._insertBlocks.mock.calls[0][0]
		expect(inserted.map((b: Block) => b.type)).toEqual([
			'header',
			'paragraph',
			'table',
		])
	})

	it('defers to EditorJS for internal block paste (x-editor-js clipboard)', () => {
		const e = fakeEvent({
			'application/x-editor-js': '[{"type":"paragraph"}]',
			'text/html': '<p>hi</p>',
		})
		block._onNativePaste(e)
		expect(e.preventDefault).not.toHaveBeenCalled()
		expect(block._insertBlocks).not.toHaveBeenCalled()
	})

	it('leaves plain non-markdown text to the default handler', () => {
		const e = fakeEvent({ 'text/plain': 'just a sentence' })
		block._onNativePaste(e)
		expect(e.preventDefault).not.toHaveBeenCalled()
		expect(block._insertBlocks).not.toHaveBeenCalled()
		expect(block._insertMarkdownAsBlocks).not.toHaveBeenCalled()
	})
})

describe('pasted code block language detection', () => {
	it.each([
		[
			'reads language- class from an inner <code>',
			'<pre><code class="language-python">x = 1</code></pre>',
			'python',
		],
		[
			'reads language- class from the <pre> itself (Prism markup)',
			'<pre class="language-javascript"><code>let x</code></pre>',
			'javascript',
		],
		[
			'reads lang- and brush: variants (lang-)',
			'<pre><code class="lang-ruby">x</code></pre>',
			'ruby',
		],
		[
			'reads lang- and brush: variants (brush:)',
			'<pre class="brush: php">x</pre>',
			'php',
		],
		[
			'falls back to plaintext when no language class is present',
			'<pre>plain</pre>',
			'plaintext',
		],
		[
			'ignores language- as a substring of an unrelated class',
			'<pre class="prism-language-toolbar">x</pre>',
			'plaintext',
		],
		[
			'prefers the inner <code> language over a generic <pre> class',
			'<pre class="language-markup"><code class="language-python">x = 1</code></pre>',
			'python',
		],
	])('%s', (_case, html, language) => {
		const blocks = parse(html)
		expect(blocks[0].type).toBe('codeBox')
		expect(blocks[0].data.language).toBe(language)
	})
})

describe('_checkMarkdownAfterEnter: markdown image syntax', () => {
	// `![alt](url)` + Enter converted to an image block with `{file: {url}}`,
	// which SimpleImage never reads, so the block rendered blank (dfb9e2e7b).
	it('converts to an image block in the shape SimpleImage reads', () => {
		const block = newBlock()
		block.wrapper = document.createElement('div')
		block.wrapper.textContent = '![The gut](https://example.test/gut.png)'
		const convert = vi
			.spyOn(block, '_replaceWithImage')
			.mockReturnValue(undefined)

		block._checkMarkdownAfterEnter()

		expect(convert).toHaveBeenCalledWith({
			url: 'https://example.test/gut.png',
			caption: 'The gut',
		})
	})

	// The caption is HTML to SimpleImage, as on the paste path.
	it('escapes the alt text it carries into the caption', () => {
		const block = newBlock()
		block.wrapper = document.createElement('div')
		block.wrapper.textContent = '![<b>bold</b>](https://example.test/a.png)'
		const convert = vi
			.spyOn(block, '_replaceWithImage')
			.mockReturnValue(undefined)

		block._checkMarkdownAfterEnter()

		expect(convert).toHaveBeenCalledWith({
			url: 'https://example.test/a.png',
			caption: '&lt;b&gt;bold&lt;/b&gt;',
		})
	})
})

describe('_replaceWithImage', () => {
	// Enter has already moved the caret to a new block, so the image replaces the
	// block holding the markdown, not the current one.
	it('replaces the block that holds the markdown, not the current block', () => {
		const block = newBlock()
		block.wrapper = document.createElement('div')
		const holders = [
			document.createElement('div'),
			document.createElement('div'),
		]
		holders[0].appendChild(block.wrapper)
		const insert = vi.fn()
		block.api = {
			blocks: {
				getBlocksCount: () => 2,
				getBlockByIndex: (i) => ({ holder: holders[i] }),
				getCurrentBlockIndex: () => 1,
				insert,
			},
		}

		block._replaceWithImage({ url: 'https://example.test/a.png', caption: '' })

		expect(insert).toHaveBeenCalledWith(
			'image',
			{ url: 'https://example.test/a.png', caption: '' },
			{},
			0,
			false,
			true
		)
	})
})
