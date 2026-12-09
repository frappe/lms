import { describe, expect, it, vi } from 'vitest'
import { convertBodyToBlocks, getMacroArg } from '@/utils/lessonMacros'
import { Markdown } from '@/utils/markdownParser'
import CodeBox from '@/utils/code'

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
