import { defineComponent } from 'vue'
import { mount } from '@vue/test-utils'

/** Runs a composable inside a mounted component, for inject, provide and lifecycle hooks. */
export function withSetup<T>(
	setup: () => T,
	provide: Record<string | symbol, unknown> = {}
): T {
	let result!: T
	mount(
		defineComponent({
			setup() {
				result = setup()
				return () => null
			},
		}),
		{ global: { provide } }
	)
	return result
}
