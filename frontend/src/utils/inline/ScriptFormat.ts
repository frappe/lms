import { BaseInline } from './BaseInline'
import subscriptIcon from 'lucide-static/icons/subscript.svg?raw'
import superscriptIcon from 'lucide-static/icons/superscript.svg?raw'

function scriptTool(element: 'sub' | 'sup', title: () => string) {
	return class extends BaseInline {
		static get title(): string {
			return title()
		}

		static get sanitize(): Record<string, boolean> {
			return { [element]: true }
		}

		protected get tag(): string {
			return element.toUpperCase()
		}

		protected get icon(): string {
			return element === 'sub' ? subscriptIcon : superscriptIcon
		}
	}
}

export const Subscript = scriptTool('sub', () => __('Subscript'))
export const Superscript = scriptTool('sup', () => __('Superscript'))
