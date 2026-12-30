import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import fs from 'node:fs'
import path from 'path'
import { VitePWA } from 'vite-plugin-pwa'
import { viteStaticCopy } from 'vite-plugin-static-copy'

// `@framework/ui` is imported by name and resolved through node_modules, so the
// link there is load-bearing rather than a convenience. package.json declares it
// as `link:../../frappe/ui`, which is correct from apps/lms/frontend and wrong
// from a git worktree of this app: that resolves to
// `apps/lms/.lms-worktrees/frappe/ui`, which nothing creates. An install there
// leaves a link into empty space and the only symptom is "Failed to resolve
// import @framework/ui/ConditionBuilder", naming neither the link nor the fix.
//
// Nothing here can repair it, since yarn owns that path, so this says so instead,
// with the command. It asks only whether the link leads anywhere: realpathSync
// throws on a dangling symlink, which is exactly the worktree case. A checkout
// with no frappe app beside it has no link at all and reaches vite's own
// "does the file exist?", which is the right error for a missing source.
function assertFrameworkUiLinked(frontend) {
	const link = path.join(frontend, 'node_modules', '@framework', 'ui')
	try {
		if (fs.statSync(fs.realpathSync(link)).isDirectory()) return
	} catch {
		// falls through to the throw below
	}
	if (!fs.existsSync(path.dirname(link))) return
	throw new Error(
		`@framework/ui at ${link} does not lead anywhere.\n` +
			"package.json's `link:../../frappe/ui` only resolves from apps/lms/frontend.\n" +
			'Repair it with:\n  ln -sfn <path to apps/frappe/ui> ' +
			link
	)
}

export default defineConfig(async ({ mode }) => {
	assertFrameworkUiLinked(import.meta.dirname)
	const frappeui = await importFrappeUIPlugin()
	// Imported after the link check, so a broken link gets that error instead.
	const { default: frameworkUI } = await import('@framework/ui/vite')

	const config = {
		define: {
			__VUE_PROD_HYDRATION_MISMATCH_DETAILS__: 'false',
		},
		plugins: [
			frappeui({
				frappeProxy: true,
				lucideIcons: true,
				jinjaBootData: true,
				buildConfig: {
					indexHtmlPath: '../lms/www/_lms.html',
				},
			}),
			vue(),
			frameworkUI(),
			flowLauncherInDev(),
			VitePWA({
				registerType: 'autoUpdate',
				devOptions: {
					enabled: false,
				},
				workbox: {
					cleanupOutdatedCaches: true,
					maximumFileSizeToCacheInBytes: 5 * 1024 * 1024,
					globDirectory: '/assets/lms/frontend',
					globPatterns: ['**/*.{js,ts,css,html,svg}'],
					runtimeCaching: [
						{
							urlPattern: ({ request }) =>
								request.destination === 'document',
							handler: 'NetworkFirst',
							options: {
								cacheName: 'html-cache',
							},
						},
					],
				},
				manifest: false,
			}),
			// pdf.js needs cMaps (CJK), standard_fonts (non-embedded fonts) and wasm
			// (JPEG2000/JBIG2 scans) as sibling assets, or those PDFs render blank and
			// look like a pdf.js bug. Copy them under pdfjs/; PdfBlock.vue points
			// cMapUrl/standardFontDataUrl/wasmUrl at `${BASE_URL}pdfjs/...`. Served in
			// dev too (static-copy dev middleware).
			viteStaticCopy({
				targets: [
					// stripBase: the plugin keeps the source path under dest
					// otherwise (pdfjs/cmaps/node_modules/pdfjs-dist/cmaps/...).
					{
						src: 'node_modules/pdfjs-dist/cmaps/*',
						dest: 'pdfjs/cmaps',
						rename: { stripBase: true },
					},
					{
						src: 'node_modules/pdfjs-dist/standard_fonts/*',
						dest: 'pdfjs/standard_fonts',
						rename: { stripBase: true },
					},
					{
						src: 'node_modules/pdfjs-dist/wasm/{jbig2,openjpeg,qcms}*',
						dest: 'pdfjs/wasm',
						rename: { stripBase: true },
					},
				],
			}),
		],
		server: {
			// The linked @framework/ui (apps/frappe/ui) is imported by name and
			// resolved through its `exports`, so in dev vite serves it from source,
			// outside this root, hence the allowance helpdesk makes for it too.
			// Named by resolved path rather than by counting `..` levels: `../..`
			// is apps/ only from apps/lms/frontend, and a worktree of this app sits
			// two levels deeper, where it lands on .lms-worktrees/ and the framework
			// files 403 with "not allowed to be served".
			fs: {
				allow: ['..', '../..', '../../..', '../../../..'],
			},
			allowedHosts: true,
			// SCORM packages are served by Frappe's SCORMRenderer at /scorm/... and, behind
			// a play token, /scorm-play/... (this prefix matches both).
			// frappeProxy only forwards ^/(desk|app|login|api|assets|files|private),
			// so without this the iframe's /scorm URL hits the SPA fallback and renders
			// blank. The `router` mirrors frappeProxy: Frappe resolves the site from the
			// Host header, so we must forward to http://<site>:8000; a bare 127.0.0.1
			// target makes Frappe 404 with "127.0.0.1 does not exist". (Backend :8000.)
			proxy: {
				'/scorm': {
					target: 'http://127.0.0.1:8000',
					router: (req) =>
						`http://${req.headers.host.split(':')[0]}:8000`,
				},
			},
		},
		resolve: {
			alias: {
				'@': path.resolve(import.meta.dirname, 'src'),
			},
			// Force one copy of prosemirror; duplicate copies break tiptap's
			// instanceof checks and crash the list buttons.
			dedupe: [
				'prosemirror-model',
				'prosemirror-state',
				'prosemirror-view',
				'prosemirror-transform',
				// A nested second copy of these makes the html language throw
				// while parsing and leaves javascript with no syntax tree.
				'@codemirror/language',
				'@codemirror/state',
				'@codemirror/view',
				'@lezer/common',
				'@lezer/lr',
				'@lezer/highlight',
			],
		},
		optimizeDeps: {
			include: [
				'tailwind.config.js',
				'highlight.js',
				'plyr',
				// frappe-ui is excluded below, so a subpath only it imports is served
				// raw beside a pre-bundled sibling: a second `echarts/core` or
				// `@codemirror/state`. Bundle each family in one run, as Insights does.
				'echarts/core',
				'echarts/charts',
				'echarts/components',
				'echarts/renderers',
				'echarts/features',
				'@codemirror/state',
				'@codemirror/view',
				'@codemirror/language',
				'@codemirror/commands',
				'@codemirror/search',
				'@codemirror/autocomplete',
				'@codemirror/lang-html',
				'@codemirror/lang-javascript',
				'@lezer/common',
				'@lezer/highlight',
			],
			// @framework/ui joins frappe-ui here: pre-bundling its Onboarding index
			// inlines onboarding.ts, while its .vue files are served raw and import the
			// same file from source. Two module copies: the sidebar fills one step
			// list, the panel reads the other and shows 0/0 steps and NaN%.
			exclude:
				mode === 'production' ? [] : ['frappe-ui', '@framework/ui'],
		},
	}
	return config
})

async function importFrappeUIPlugin() {
	const module = await import('frappe-ui/vite')
	return module.default
}

/**
 * Frappe adds Flow's launcher to the /lms pages it serves; the dev server's page
 * never passes through Frappe, so it adds the same script from the bench's
 * built assets. Missing until Frappe's assets are built.
 */
function flowLauncherInDev() {
	const manifest = path.resolve(
		import.meta.dirname,
		'../../../sites/assets/assets.json'
	)
	return {
		name: 'lms-flow-launcher-in-dev',
		apply: 'serve',
		transformIndexHtml(html) {
			if (!fs.existsSync(manifest)) return html
			const assets = JSON.parse(fs.readFileSync(manifest, 'utf8'))
			const launcher = assets['flow_launcher.bundle.js']
			if (!launcher) return html
			const island = assets['frappe.flow.chat.island.js'] || ''
			const islandCss = assets['frappe.flow.chat.island.css'] || ''
			return html.replace(
				'</body>',
				`<script src="${launcher}" defer data-island="${island}" data-island-css="${islandCss}"></script></body>`
			)
		},
	}
}
