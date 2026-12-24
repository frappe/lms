import { computed, reactive, ref, toRaw, watch } from 'vue'
import { useFrappeGetCall } from '@/data'
import router from '@/router'
import { studentViewMode } from '@/composables/useStudentView'
import type {
	QuizDetails,
	QuizQuestionDetails,
	QuizQuestionRow,
	QuizWithQuestions,
} from '@/types'

const shuffle = <T>(array: T[]): T[] => {
	for (let i = array.length - 1; i > 0; i--) {
		const j = Math.floor(Math.random() * (i + 1))
		;[array[i], array[j]] = [array[j], array[i]]
	}
	return array
}

/** The quiz and every question's content, in one round trip. */
export function useQuizContent(quizName: () => string) {
	const questions = ref<QuizQuestionRow[]>([])
	const questionsByName = ref<Record<string, QuizQuestionDetails>>({})

	// Data drives the questions, not onSuccess: a remount can be served from the
	// cache without a fetch of its own.
	const read = useFrappeGetCall<{ message: QuizWithQuestions }>(
		'lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_with_questions',
		() => ({
			quiz: quizName(),
			// Lesson blocks mount outside the page's provide(), so read the URL.
			student_view: studentViewMode(
				router.currentRoute.value.query.studentView
			),
		})
	)

	const quiz = reactive({
		data: computed<QuizDetails | null>(() => {
			const doc = read.data.value?.message?.quiz
			return doc ? { ...doc, duration: parseInt(String(doc.duration)) } : null
		}),
		error: read.error,
		loading: read.isValidating,
		reload: () => read.mutate(),
	})

	// A shared link reaches students who are not in a course or batch that uses the
	// quiz. The server refuses them, and without this the page rendered nothing.
	const noQuizAccess = computed(
		() => quiz.error?.exc_type === 'PermissionError'
	)

	const errorTitle = computed(() =>
		noQuizAccess.value
			? __("You don't have access to this quiz")
			: __("This quiz couldn't load")
	)

	const populateQuestions = (): void => {
		const data = quiz.data
		const rows = Array.isArray(data?.questions) ? data.questions : []
		// Drop rows whose question no longer resolves: a phantom row lets the open
		// question go null mid-quiz and blanks the lesson. Learners get no question
		// content until they start, so their rows only count questions.
		const resolvable = Object.keys(questionsByName.value).length
			? rows.filter(
					(row) => row?.question && questionsByName.value[row.question]
				)
			: rows
		if (!data?.shuffle_questions) {
			questions.value = resolvable
			return
		}
		const shuffled = shuffle([...resolvable])
		questions.value = data.limit_questions_to
			? shuffled.slice(0, data.limit_questions_to)
			: shuffled
	}

	watch(
		read.data,
		(body) => {
			if (!body) return
			// A copy: checking an answer writes explanations into these rows.
			questionsByName.value = structuredClone(
				toRaw(body.message?.questions_by_name || {})
			)
			populateQuestions()
		},
		{ immediate: true }
	)

	return {
		quiz,
		questions,
		questionsByName,
		noQuizAccess,
		errorTitle,
		populateQuestions,
	}
}
