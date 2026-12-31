import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import frameworkUI from '@framework/ui/vite'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { lucideIconsPlugin } from 'frappe-ui/vite'
import Components from 'unplugin-vue-components/vite'
import IconsResolver from 'unplugin-icons/resolver'

// autoprefixer's browserslist nags, once per run, that caniuse-lite is old.
// That is a dependency-freshness notice for whoever bumps packages, and the
// test output is not where anyone acts on it.
process.env.BROWSERSLIST_IGNORE_OLD_DATA = 'true'

export default defineConfig({
	// `import { X } from 'frappe-ui'` resolves the entire barrel (src/index.ts,
	// incl. DatePicker/Dialog/Select), because frappe-ui here is an installed
	// npm package, not a symlinked working copy.
	// frappe-ui/vite's `barrelImports` plugin only rewrites named imports to deep,
	// single-component paths for a symlinked/working-copy install (`linkedOnly`
	// defaults true); tried forcing `linkedOnly: false` to narrow this and it broke
	// the tests that `vi.mock('frappe-ui')`, because it rewrites app code's `import { createResource } from 'frappe-ui'` etc. to a
	// deep path *before* those tests' `vi.mock('frappe-ui', ...)` gets a chance to
	// intercept it. The default (`linkedOnly: true`) is a no-op for this same reason
	// in reverse (skips rewriting), so it was left out entirely rather than added
	// for no effect. Net effect: mounting ANY unmocked frappe-ui export currently
	// evaluates the whole barrel's module graph, same as a real (non-linked) dev
	// server today, not a test-only gap.
	//
	// The icon plugins are what frappe-ui/vite's `lucideIcons()` returns, minus
	// two things a test run must not do: write `components.d.ts` and
	// `auto-imports.d.ts` (both tracked), and register the auto-import plugin,
	// which LMS gives nothing to import. `<LucideX>` tags and @framework/ui's
	// `~icons/lucide/*` imports still resolve as in the app build.
	plugins: [
		vue(),
		frameworkUI(),
		Components({
			resolvers: [
				IconsResolver({ prefix: false, enabledCollections: ['lucide'] }),
			],
			dts: false,
		}),
		lucideIconsPlugin(),
	],
	test: {
		environment: 'jsdom',
		globals: true,
		include: ['src/tests/**/*.test.{ts,js}'],
		// Stubs `__` and registers the directives the way main.js does.
		setupFiles: ['src/tests/setup.ts'],
		// The default 5s is wall-clock, and the files that mount Quiz.vue or the
		// command palette can lose that race on a loaded machine.
		testTimeout: 20000,
		server: {
			// frappe-ui ships plain-ESM files with extensionless relative imports
			// (valid under Vite's resolver, invalid under Node's strict ESM loader).
			// Vitest externalizes node_modules to Node's loader by default; inlining
			// keeps frappe-ui on Vite's transform/resolve pipeline, matching dev/build.
			// tiptap and ProseMirror are inlined so `resolve.dedupe` below reaches
			// them: @tiptap/pm nests a second prosemirror-model, and a node from one
			// copy fails the other's instanceof checks.
			deps: {
				inline: ['frappe-ui', /@tiptap\//, /prosemirror-/],
			},
		},
	},
	resolve: {
		alias: {
			'@': path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'src'),
		},
		// Match vite.config.js so tests load one ProseMirror and CodeMirror/Lezer
		// like the build.
		dedupe: [
			'prosemirror-model',
			'prosemirror-state',
			'prosemirror-view',
			'prosemirror-transform',
			'@codemirror/language',
			'@codemirror/state',
			'@codemirror/view',
			'@lezer/common',
			'@lezer/lr',
			'@lezer/highlight',
		],
	},
})
