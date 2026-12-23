import { format } from 'node:util'
import { afterAll, afterEach, beforeAll, vi } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'

// main.js puts `__` on window. Mirrors translate(): `__(message, [args])` fills
// the message, and a message with {0} and no args returns a { format } object.
const fill = (message: string, args: unknown[]) =>
	message.replace(/{(\d+)}/g, (match, index) =>
		args[Number(index)] === undefined ? match : String(args[Number(index)])
	)
vi.stubGlobal('__', (message: string, args?: unknown[]) => {
	if (Array.isArray(args)) return fill(message, args)
	if (!/{\d+}/.test(message)) return message
	return { format: (...values: unknown[]) => fill(message, values) }
})

// jsdom has no matchMedia, and plyr, which @/utils imports, calls it on import.
if (typeof window !== 'undefined')
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {},
	})) as unknown as typeof window.matchMedia

// face-api.js bundles TensorFlow, which under jsdom sees both a window and a
// process, registers a browser and then a node platform, and warns about the
// second. Nothing here runs a model.
vi.mock('face-api.js', () => ({
	nets: { tinyFaceDetector: { loadFromUri: async () => {} } },
	detectAllFaces: async () => [],
	TinyFaceDetectorOptions: class {},
}))

// A test that prints is a test with a problem nobody is looking at: a Vue
// warning, a missing stub, a rejected promise caught and logged. Every console
// call is recorded instead of printed and fails the test that made it. A test
// that expects output spies on the method itself, which replaces this recorder
// for that test only.
//
// The allow-list is for output a test cannot fix. Each entry names its source.
const ALLOWED = [
	// reka-ui's dev check on frappe-ui's Dialog, which sets aria-describedby
	// even when it renders no DialogDescription.
	/^Warning: Missing `Description` or `aria-describedby="undefined"` for DialogContent\.$/,
]

const printed: string[] = []
for (const method of ['error', 'warn', 'log', 'info', 'debug'] as const) {
	console[method] = (...args: unknown[]) => {
		const line = format(...args)
		if (!ALLOWED.some((pattern) => pattern.test(line))) {
			printed.push(`console.${method}: ${line}`)
		}
	}
}

const assertSilent = (when: string) => {
	if (!printed.length) return
	const lines = printed.splice(0)
	throw new Error(`${when} printed to the console:\n${lines.join('\n')}`)
}

// Registered first so it runs last, after every cleanup hook below and in the
// test file has had its chance to warn.
afterEach(() => assertSilent('This test'))
beforeAll(() => assertSilent('Importing this file'))
afterAll(() => assertSilent('A hook in this file'))

afterEach(() => {
	vi.restoreAllMocks()
	vi.useRealTimers()
})

if (typeof window !== 'undefined') {
	const { config } = await import('@vue/test-utils')
	const { safeHtml, vExternal } = await import('../directives')

	// main.js registers these on the app, so a component that uses one renders
	// wrong under a bare mount() and the failure looks like missing data rather
	// than a missing directive. Registering them here keeps component tests
	// rendering what the app renders. Skipped under `@vitest-environment node`,
	// where nothing mounts and DOMPurify has no window to bind to.
	config.global.mocks = { ...config.global.mocks, __: globalThis.__ }
	config.global.directives = {
		...config.global.directives,
		'safe-html': safeHtml,
		external: vExternal,
	}

	// Unmounts whatever a test left mounted. VTU's enableAutoUnmount cannot be
	// used here: it unmounts unconditionally, and a test that already unmounted
	// its wrapper would then make Vue warn about unmounting an unmounted app.
	const roots: VueWrapper[] = []
	config.plugins.VueWrapper.install((wrapper) => {
		if ((wrapper as unknown as { __app: unknown }).__app) roots.push(wrapper)
		return {}
	})

	// Globals a test replaces with Object.defineProperty or a plain assignment,
	// which vi.restoreAllMocks does not undo. Snapshotted after the file's own
	// module-level setup has run, so a file-wide polyfill survives.
	const STUBBED = [
		'innerWidth',
		'innerHeight',
		'matchMedia',
		'open',
		'requestAnimationFrame',
		'cancelAnimationFrame',
		'ResizeObserver',
		'IntersectionObserver',
	]
	let globals: Record<string, PropertyDescriptor | undefined> = {}
	let href = ''
	const attributes = (el: Element) =>
		Array.from(el.attributes, ({ name, value }) => [name, value] as const)
	let htmlAttributes: (readonly [string, string])[] = []
	let bodyAttributes: (readonly [string, string])[] = []

	beforeAll(() => {
		globals = Object.fromEntries(
			STUBBED.map((key) => [key, Object.getOwnPropertyDescriptor(window, key)])
		)
		href = window.location.href
		htmlAttributes = attributes(document.documentElement)
		bodyAttributes = attributes(document.body)
	})

	const restoreAttributes = (
		el: Element,
		saved: (readonly [string, string])[]
	) => {
		for (const { name } of Array.from(el.attributes)) el.removeAttribute(name)
		for (const [name, value] of saved) el.setAttribute(name, value)
	}

	afterEach(() => {
		for (const wrapper of roots.splice(0)) {
			if (!wrapper.vm?.$.isUnmounted) wrapper.unmount()
		}
		document.body.innerHTML = ''
		restoreAttributes(document.documentElement, htmlAttributes)
		restoreAttributes(document.body, bodyAttributes)
		localStorage.clear()
		sessionStorage.clear()
		if (window.location.href !== href)
			window.history.replaceState(null, '', href)
		for (const [key, descriptor] of Object.entries(globals)) {
			if (descriptor) Object.defineProperty(window, key, descriptor)
			else delete (window as unknown as Record<string, unknown>)[key]
		}
	})
}
