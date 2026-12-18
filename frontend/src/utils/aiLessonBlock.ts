import type { App } from 'vue'
import { mountBlock } from '@/utils/blockMount'
import AILessonBlock from '@/components/Courses/AILessonBlock.vue'
import AILessonBlockPreview from '@/components/Courses/AILessonBlockPreview.vue'

export type AIBlockKind = 'lumi' | 'roleplay' | 'scenario' | 'finish'
export const AI_BLOCK_KINDS: AIBlockKind[] = [
	'lumi',
	'roleplay',
	'scenario',
	'finish',
]

interface Config {
	lesson?: string
	course?: string
	/** "Lesson 1 of 5", for a lesson with Lumi's own header strip; read when it shows. */
	stepLabel?: () => string
}

/**
 * The AI part of a lesson in a course built with AI: Lumi teaching, a role-play, a scenario or
 * the Finish summary. The plan writes these blocks; the Plan tab changes them. In the lesson
 * the learner does it; in the editor it shows what the block holds, and saves it untouched.
 */
export function aiLessonTool(kind: AIBlockKind) {
	return class AILessonTool {
		data: Record<string, unknown>
		readOnly: boolean
		config: Config
		wrapper!: HTMLDivElement
		app: App | null = null

		constructor({
			data,
			readOnly,
			config,
		}: {
			data: Record<string, unknown>
			readOnly: boolean
			config?: Config
		}) {
			this.data = data || {}
			this.readOnly = readOnly
			this.config = config || {}
		}

		static get isReadOnlySupported() {
			return true
		}

		render(): HTMLDivElement {
			this.wrapper = document.createElement('div')
			this.app = this.readOnly
				? mountBlock(this.wrapper, AILessonBlock, {
						kind,
						lesson: this.config.lesson,
						course: this.config.course,
						stepLabel: this.config.stepLabel,
				  })
				: mountBlock(
						this.wrapper,
						AILessonBlockPreview,
						{ kind, data: this.data },
						{ preview: true }
				  )
			return this.wrapper
		}

		destroy(): void {
			this.app?.unmount()
			this.app = null
		}

		save(): Record<string, unknown> {
			return this.data
		}
	}
}
