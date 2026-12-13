import EditorInlineCode from '@editorjs/inline-code'
import codeIcon from 'lucide-static/icons/code.svg?raw'

export class InlineCode extends EditorInlineCode {
	static get title() {
		return __('Inline code')
	}

	get toolboxIcon() {
		return codeIcon
	}
}
