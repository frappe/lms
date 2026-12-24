import { reactive } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import { resourceErrorMessage } from '@/utils/resource'

/**
 * Writing a check's questions again takes about a minute, and the author need not wait in the
 * dialog that asked for it. The work is followed here, outside any page: a toast says it has
 * started, the dialog can close, and a second toast says when the questions are ready.
 */

const POLL_MS = 2000
const GIVE_UP_MS = 3 * 60 * 1000
/** Long enough to read both lines before it goes. */
export const REWRITE_TOAST_MS = 6000
/** Sent when a check's new questions are in, so a page showing its course can load them. */
export const CHECK_REWRITTEN = 'lms:check-rewritten'

const running = reactive(new Set<string>())

export const isRewriting = (lesson: string): boolean => running.has(lesson)

export async function rewriteCheck(lesson: {
	name: string
	title?: string
	course: string
}): Promise<void> {
	if (running.has(lesson.name)) return
	running.add(lesson.name)
	let session: string
	try {
		const { message } = await useFrappe().call.post<{ message: string }>(
			'lms.lms.ai.api.rewrite_check_questions',
			{ lesson: lesson.name }
		)
		session = message
	} catch (err) {
		running.delete(lesson.name)
		toast.error(resourceErrorMessage(err))
		return
	}
	toast.info(__('Writing new questions'), {
		description: __('About a minute, no need to wait here'),
		duration: REWRITE_TOAST_MS,
	})
	follow(lesson, session, Date.now() + GIVE_UP_MS)
}

function follow(
	lesson: { name: string; title?: string; course: string },
	session: string,
	gaveUpAt: number
): void {
	setTimeout(async () => {
		try {
			const { message: state } = await useFrappe().call.post<{
				message: { running: boolean; error: string | null }
			}>('lms.lms.ai.api.check_questions_state', { session })
			if (state.running && Date.now() < gaveUpAt)
				return follow(lesson, session, gaveUpAt)
			running.delete(lesson.name)
			if (state.running)
				return toast.error(__('The questions are taking too long. Try again.'))
			if (state.error) return toast.error(state.error)
			toast.success(__('New questions are ready'), {
				description: lesson.title,
				duration: REWRITE_TOAST_MS,
			})
			window.dispatchEvent(
				new CustomEvent(CHECK_REWRITTEN, {
					detail: { course: lesson.course, lesson: lesson.name },
				})
			)
		} catch (err) {
			running.delete(lesson.name)
			toast.error(resourceErrorMessage(err))
		}
	}, POLL_MS)
}
