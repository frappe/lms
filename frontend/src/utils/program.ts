import { createApp, h, markRaw } from 'vue'
import type { App } from 'vue'
import type { BlockAPI } from '@editorjs/editorjs'
import { registerDirectives } from '@/directives'
import { Code } from 'lucide-vue-next'
import translationPlugin from '@/translation'
import ProgrammingExerciseModal from '@/components/Modals/ProgrammingExerciseModal.vue'
import { useFrappe } from '@/data'
import { usersStore } from '@/stores/user'
import { mountBlock, mountPreview } from '@/utils/blockMount'
import AssessmentBlock from '@/components/Assessment/AssessmentBlock.vue'
import ProgrammingExerciseSubmission from '@/pages/ProgrammingExercises/ProgrammingExerciseSubmission.vue'

export class Program {
	data: any
	api: any
	readOnly: boolean
	wrapper!: HTMLDivElement
	app: App | null = null
	destroyed = false
	studentView: boolean
	block?: BlockAPI

	constructor({
		data,
		api,
		readOnly,
		config,
		block,
	}: {
		data: any
		api: any
		readOnly: boolean
		config?: { studentView?: boolean }
		block?: BlockAPI
	}) {
		this.data = data
		this.api = api
		this.readOnly = readOnly
		this.block = block
		// The block is its own Vue app, outside the lesson's provide/inject, so
		// Student View reaches it through the tool config.
		this.studentView = Boolean(config?.studentView)
	}

	static get toolbox() {
		const app = createApp({
			render: () => h(Code, { size: 5, strokeWidth: 1.5 }),
		})
		registerDirectives(app)

		const div = document.createElement('div')
		app.mount(div)

		return {
			title: __('Programming Exercise'),
			icon: div.innerHTML,
		}
	}

	static get isReadOnlySupported() {
		return true
	}

	render() {
		this.wrapper = document.createElement('div')
		this.wrapper.className = 'not-prose my-5'
		if (Object.keys(this.data).length) {
			this.renderExercise(this.data.exercise)
		} else {
			this.renderModal()
		}
		return this.wrapper
	}

	renderModal() {
		if (this.readOnly) {
			return
		}
		const app = createApp(ProgrammingExerciseModal, {
			onSave: (exercise: string) => {
				this.data.exercise = exercise
				this.app?.unmount()
				this.renderExercise(exercise)
				this.block?.dispatchChange()
			},
		})
		registerDirectives(app)
		app.use(translationPlugin)
		app.mount(this.wrapper)
		this.app = app
	}

	renderExercise(exercise: string) {
		if (this.readOnly) {
			const { userResource } = usersStore()
			if (!userResource.data) {
				this.mountSubmission(exercise, 'new')
				return
			}
			useFrappe()
				.call.get<{ message: string | null }>(
					'lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_own_submission',
					{ exercise }
				)
				.then(({ message }) => message)
				.catch(() => null)
				.then((name) => {
					// The block can be destroyed before the lookup answers.
					if (this.destroyed) return
					this.mountSubmission(exercise, name || 'new')
				})
			return
		}
		this.app = mountPreview(this.wrapper, 'exercise', exercise)
	}

	mountSubmission(exercise: string, submissionID: string): void {
		this.app = mountBlock(this.wrapper, AssessmentBlock, {
			is: markRaw(ProgrammingExerciseSubmission),
			props: {
				exerciseID: exercise,
				submissionID,
				studentView: this.studentView,
			},
			studentView: this.studentView,
		})
	}

	destroy(): void {
		this.destroyed = true
		this.app?.unmount()
		this.app = null
	}

	save() {
		if (!this.data.exercise) return {}
		return {
			exercise: this.data.exercise,
		}
	}
}
