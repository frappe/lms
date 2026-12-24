import { nextTick, onBeforeUnmount, ref } from 'vue'
import type { Ref } from 'vue'
import EditorJS from '@editorjs/editorjs'
import { getEditorTools, sanitizeEditorJs } from '@/utils'
import { parseStoredEditorJs } from '@/utils/lessonForm'
import { keepSelectAllInField } from '@/utils/selectAllInField'
import { textDirection } from '@/utils/textDirection'
import type { LessonPayload } from './types'

// A single stored block is EditorJS's empty default, so notes only count from
// two up. Unreadable notes render nothing at all.
export const hasInstructorNotesToRender = (
	instructorContent: string | null | undefined
): instructorContent is string =>
	(parseStoredEditorJs(instructorContent)?.blocks?.length ?? 0) > 1

const openLinksInNewTab = (holder: string): void => {
	document
		.getElementById(holder)
		?.querySelectorAll('a')
		.forEach((a) => {
			a.setAttribute('target', '_blank')
			a.setAttribute('rel', 'noopener noreferrer')
		})
}

interface EditorSources {
	lessonData: Ref<LessonPayload | undefined>
	courseName: () => string
	isStudentView: Ref<boolean>
	stepLabel: () => string
}

/** Renders the lesson body and the instructor notes as read-only EditorJS instances. */
export function useLessonEditors({
	lessonData,
	courseName,
	isStudentView,
	stepLabel,
}: EditorSources) {
	const editor = ref<EditorJS | null>(null)
	const instructorEditor = ref<EditorJS | null>(null)
	// The stored body would not parse, so there is nothing to render.
	const contentUnreadable = ref(false)

	// Returns null when the stored payload will not parse. Throwing would abort
	// the lesson setup half-way and take the timer, video sources and notes with it.
	const renderEditor = (holder: string, content: string): EditorJS | null => {
		const data = parseStoredEditorJs(content)
		if (!data) return null
		// A fresh child per editor, so a late destroy() of the previous one cannot
		// empty it. Attached after render: the holder is under a v-if.
		const host = document.createElement('div')
		host.addEventListener('keydown', keepSelectAllInField, true)
		nextTick(() => document.getElementById(holder)?.replaceChildren(host))
		return new EditorJS({
			holder: host,
			tools: getEditorTools(
				false,
				{},
				{
					studentView: isStudentView.value,
					lesson: lessonData.value?.name,
					course: courseName(),
					// A getter: the outline that numbers the lesson loads after the editor.
					stepLabel,
				}
			),
			data: sanitizeEditorJs(data),
			readOnly: true,
			defaultBlock: 'embed',
			i18n: { direction: textDirection() },
			onReady: () => openLinksInNewTab(holder),
		})
	}

	// destroy() runs each block tool's destroy(), which unmounts the inline
	// assessment apps. Waits for isReady: destroy() throws on a starting editor.
	const destroyEditor = (instance: EditorJS | null): void => {
		instance?.isReady.then(() => instance.destroy()).catch(() => {})
	}

	// A lesson reloads in place too, say when Student view switches to Enrolled. Its old
	// editor goes first: left running, its blocks keep patching nodes no longer on the page.
	const destroy = (): void => {
		destroyEditor(editor.value)
		destroyEditor(instructorEditor.value)
		editor.value = null
		instructorEditor.value = null
	}

	/** Returns a promise that settles when the lesson body is ready, if there is one. */
	const render = (data: LessonPayload): Promise<void> | undefined => {
		contentUnreadable.value = false
		if (data.content) {
			editor.value = renderEditor('editor', data.content)
			contentUnreadable.value = !editor.value
		}
		if (hasInstructorNotesToRender(data.instructor_content))
			instructorEditor.value = renderEditor(
				'instructor-content',
				data.instructor_content
			)
		return editor.value?.isReady
	}

	onBeforeUnmount(destroy)

	return { contentUnreadable, render, destroy }
}
