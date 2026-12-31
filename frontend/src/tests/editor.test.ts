import { describe, expect, it, vi } from 'vitest'
import { convertBodyToBlocks, getMacroArg } from '@/utils/lessonMacros'
import { Markdown } from '@/utils/markdownParser'
import CodeBox from '@/utils/code'
import { sanitizeEditorJs } from '@/utils'

describe('a legacy lesson body', () => {
	const blocks = (body: string, youtube?: string) =>
		convertBodyToBlocks({ body, youtube })

	// upload.js renders a PDF on file_type 'PDF'; lowercase fell through to a broken <img>.
	it('becomes upload blocks typed by extension, PDF uppercase, query string ignored', () => {
		const [pdf, video, audio] = blocks(
			'{{ PDF("/files/h.pdf") }}\n{{ Video("/files/c.mp4?v=2") }}\n{{ Audio("/files/a.mp3#t=3") }}'
		)
		expect(pdf.data).toEqual({ file_url: '/files/h.pdf', file_type: 'PDF' })
		expect([video.data.file_type, audio.data.file_type]).toEqual(['mp4', 'mp3'])
	})

	// An unguarded match()[1] on a malformed macro crashed the lesson editor on open.
	it.each(['{{ Video() }}', '{{ Quiz() }}', '![]', '{{ PDF("unterminated }}'])(
		'survives the malformed macro %s',
		(line) => {
			expect(() => blocks(`${line}\n{{ PDF("/files/ok.pdf") }}`)).not.toThrow()
			expect(getMacroArg(line)).toBeNull()
		}
	)

	it.each([
		[
			'Great for C# developers',
			{ type: 'paragraph', data: { text: 'Great for C# developers' } },
		],
		[
			'## Notes on C# and F#',
			{ type: 'header', data: { text: 'Notes on C# and F#', level: 2 } },
		],
	])('reads only a leading # run as a header: %s', (body, block) => {
		expect(blocks(body)).toEqual([block])
	})

	it('carries no script or handler from its text into a block', () => {
		const [text, header] = blocks(
			'See <b>this</b><img src="/x" onerror="run()">\n# Title<script>run()</script>'
		)
		expect(text.data.text).toBe('See <b>this</b><img src="/x">')
		expect(header.data.text).toBe('Title')
	})

	it.each([
		'https://www.youtube.com/watch?v=abc123',
		'https://youtu.be/abc123',
		'abc123',
	])('embeds the youtube field %s by its id', (youtube) => {
		expect(blocks('', youtube)[0].data.embed).toBe(
			'https://www.youtube.com/embed/abc123'
		)
	})
})

describe('the blocks of a lesson', () => {
	it('show no form controls, and keep the rest of their markup', () => {
		const text =
			'<b>Log in</b><form action="https://example.com"><input><button>Go</button></form>'
		const data = { blocks: [{ type: 'paragraph', data: { text } }] }
		expect(sanitizeEditorJs(data).blocks[0].data.text).toBe('<b>Log in</b>Go')
	})
})

describe('pasted HTML', () => {
	const block = () =>
		new Markdown({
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
	const parse = (html: string) => block()._parsePastedHTMLToBlocks(html)

	it.each([
		[
			'<p><strong>a</strong><em>b</em><del>c</del></p>',
			'<b>a</b><i>b</i><s>c</s>',
		],
		[
			'<p><a href="https://x.io/y">link</a></p>',
			'<a href="https://x.io/y">link</a>',
		],
		['<p><a href="javascript:alert(1)">x</a></p>', 'x'],
		['<p><a href="//evil.com/x">x</a></p>', 'x'],
		['<p><span style="color:red">red</span></p>', 'red'],
		['<p>1 &lt; 2 &amp; 3</p>', '1 &lt; 2 &amp; 3'],
	])('keeps %s as %s', (html, text) => {
		expect(parse(html)[0].data.text).toBe(text)
	})

	it('lifts images out of a list and drops the bullets they leave empty', () => {
		const parsed = parse(
			'<ul><li><img src="https://cdn.x/a.png" alt="cat"></li><li>text<ul><li>nested</li></ul></li></ul>'
		)
		expect(parsed.map((b: any) => b.type)).toEqual(['list', 'image'])
		expect(parsed[0].data.items[0]).toMatchObject({ content: 'text' })
		expect(parsed[0].data.items[0].items[0].content).toBe('nested')
		expect(parsed[1].data).toMatchObject({
			url: 'https://cdn.x/a.png',
			caption: 'cat',
		})
	})

	it.each([
		[{ 'text/html': '<h1>T</h1><p>x</p>' }, true],
		[{ 'application/x-editor-js': '[]', 'text/html': '<p>hi</p>' }, false],
		[{ 'text/plain': 'just a sentence' }, false],
	])('takes over the paste %o: %s', (clipboard, takesOver) => {
		const markdown = block()
		markdown._insertBlocks = vi.fn()
		markdown._insertMarkdownAsBlocks = vi.fn()
		const event = {
			clipboardData: {
				getData: (type: string) =>
					(clipboard as Record<string, string>)[type] || '',
			},
			preventDefault: vi.fn(),
			stopPropagation: vi.fn(),
			stopImmediatePropagation: vi.fn(),
		}
		markdown._onNativePaste(event)
		expect(markdown._insertBlocks).toHaveBeenCalledTimes(takesOver ? 1 : 0)
	})
})

// #1253: inline Markdown pasted as raw asterisks, and a paste wiped the text
// of the block it went into.
describe('pasted Markdown', () => {
	const block = (isEmpty = true) =>
		new Markdown({
			data: {},
			api: {
				blocks: {
					getCurrentBlockIndex: () => 0,
					getBlockByIndex: () => ({ isEmpty }),
					insert: vi.fn(),
					delete: vi.fn(),
				},
				caret: { setToBlock: vi.fn() },
			},
			readOnly: false,
			config: {},
		}) as any
	const paste = (data: Record<string, string>) => ({
		clipboardData: { getData: (type: string) => data[type] || '' },
		preventDefault: vi.fn(),
		stopPropagation: vi.fn(),
		stopImmediatePropagation: vi.fn(),
	})

	it.each([
		['2*3*4 and CO~2~', '2*3*4 and CO<sub>2</sub>'],
		['x^2^ and x<sup>2</sup>', 'x<sup>2</sup> and x<sup>2</sup>'],
		[
			'`**text**` ~~old~~',
			'<code class="inline-code">**text**</code> <s>old</s>',
		],
		[
			'i am *formatted* with **markdown**',
			'i am <i>formatted</i> with <b>markdown</b>',
		],
		[String.raw`\~~hello~~`, '~~hello~~'],
	])(
		'formats one pasted line %s in place, keeping the text around it',
		(input, expected) => {
			const markdown = block()
			const wrapper = markdown.render()
			document.body.append(wrapper)
			const selection = window.getSelection()!
			try {
				wrapper.textContent = 'Before replace after'
				selection.setBaseAndExtent(
					wrapper.firstChild!,
					7,
					wrapper.firstChild!,
					14
				)
				const event = new Event('paste', { bubbles: true, cancelable: true })
				Object.defineProperty(event, 'clipboardData', {
					value: {
						getData: (type: string) => (type === 'text/plain' ? input : ''),
					},
				})
				wrapper.dispatchEvent(event)
				expect(event.defaultPrevented).toBe(true)
				expect(markdown.save(wrapper).text).toBe(
					'Before ' + expected + ' after'
				)
				expect(selection.isCollapsed).toBe(true)
			} finally {
				selection.removeAllRanges()
				wrapper.remove()
			}
		}
	)

	it('keeps Markdown delimiters in link destinations', () => {
		expect(block()._parseInlineMarkdown('[*link*](/~a~/~~b~~)')).toBe(
			'<a href="/~a~/~~b~~"><i>link</i></a>'
		)
	})

	it.each([
		[{ 'text/plain': 'Para **one**\n\nPara two' }],
		[{ 'text/plain': 'CO~2~', 'text/html': '<span>CO<sub>2</sub></span>' }],
	])('leaves multi-line or rich inline pastes to EditorJS: %o', (data) => {
		const markdown = block()
		markdown._pasteInlineMarkdown = vi.fn()
		const event = paste(data)
		markdown._onNativePaste(event)
		expect(markdown._pasteInlineMarkdown).not.toHaveBeenCalled()
		expect(event.preventDefault).not.toHaveBeenCalled()
	})

	it('formats one plain line, without its trailing newline', () => {
		const markdown = block()
		markdown._pasteInlineMarkdown = vi.fn()
		const event = paste({ 'text/plain': 'CO~2~\n' })
		markdown._onNativePaste(event)
		expect(markdown._pasteInlineMarkdown).toHaveBeenCalledWith(event, 'CO~2~')
	})

	it('adds blocks after a block with text instead of replacing it', async () => {
		const markdown = block(false)
		await markdown._insertBlocks([{ type: 'paragraph', data: { text: 'a' } }])
		expect(markdown.api.blocks.insert).toHaveBeenCalledWith(
			'paragraph',
			{ text: 'a' },
			{},
			1,
			false
		)
		expect(markdown.api.blocks.delete).not.toHaveBeenCalled()
	})

	it('replaces an empty block', async () => {
		const markdown = block(true)
		await markdown._insertBlocks([{ type: 'paragraph', data: { text: 'a' } }])
		expect(markdown.api.blocks.insert.mock.calls[0][3]).toBe(0)
		expect(markdown.api.blocks.delete).toHaveBeenCalledWith(1)
	})
})

describe('typed Markdown', () => {
	const block = () =>
		new Markdown({ data: {}, api: {}, readOnly: false, config: {} }) as any
	const type = (wrapper: HTMLElement, text: string) => {
		const selection = window.getSelection()!
		for (const character of text) {
			const node = selection.anchorNode as Text
			const offset = selection.anchorOffset
			node.insertData(offset, character)
			selection.collapse(node, offset + character.length)
			wrapper.dispatchEvent(
				new InputEvent('input', { inputType: 'insertText', data: character })
			)
		}
	}
	const typing = (test: (markdown: any, wrapper: HTMLElement) => void) => {
		const markdown = block()
		const wrapper = markdown.render()
		document.body.append(wrapper)
		try {
			wrapper.append(document.createTextNode(''))
			window.getSelection()!.collapse(wrapper.firstChild, 0)
			test(markdown, wrapper)
		} finally {
			window.getSelection()!.removeAllRanges()
			wrapper.remove()
		}
	}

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
		['x^2^', 'x<sup>2</sup>'],
		[String.raw`\~~hello~~`, '~~hello~~'],
	])('saves %s after typing the closing character', (input, expected) => {
		typing((markdown, wrapper) => {
			type(wrapper, input)
			expect(markdown.save(wrapper).text).toBe(expected)
		})
	})

	it('keeps the caret node while an IME composes and saves the composed text', () => {
		typing((markdown, wrapper) => {
			type(wrapper, 'H~2~')
			const selection = window.getSelection()!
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
			expect(markdown.save(wrapper).text).toBe('H<sub>2</sub>あ')

			wrapper.dispatchEvent(
				new CompositionEvent('compositionend', { data: 'あ' })
			)
			expect(wrapper.querySelector('[data-markdown-caret]')).toBeNull()
			expect(markdown.save(wrapper).text).toBe('H<sub>2</sub>あ')
		})
	})
})

describe('a code block', () => {
	const box = (data: Record<string, unknown>, readOnly = true) =>
		new CodeBox({
			data,
			api: { listeners: { on: vi.fn(), off: vi.fn() } },
			config: {},
			readOnly,
		})
	const text = (data: Record<string, unknown>) =>
		box(data).render().querySelector('.codeBoxTextArea') as HTMLElement

	it.each([
		['a:<br>  b<br><br>c', 'a:\n  b\n\nc'],
		['line1<div>line2</div><div>line3</div>', 'line1\nline2\nline3'],
		['<p>line1</p><p>line2</p>', 'line1\nline2'],
		['<span style="color:red">const</span> x = <b>1</b>', 'const x = 1'],
	])('reads legacy markup %j as %j', (code, plain) => {
		expect(text({ code, language: 'plaintext' }).textContent).toBe(plain)
	})

	it('renders escaped markup as text, never as elements', () => {
		const area = text({
			code: '&lt;img src=x onerror=alert(1)&gt;',
			language: 'Auto-detect',
		})
		expect(area.querySelector('img')).toBeNull()
		expect(area.textContent).toBe('<img src=x onerror=alert(1)>')
	})

	// The server sanitizer mangles raw < and &&, so storage stays entity-escaped.
	it('stores plain text entity-escaped and reads it back', () => {
		const stored = 'a -&gt; b &amp;&amp; c &lt; d'
		const editable = box(
			{ code: stored, format: 'text', language: 'plaintext' },
			false
		)
		editable.render()
		expect(editable.data.code).toBe('a -> b && c < d')
		expect(editable.save(null).code).toBe(stored)
	})
})
