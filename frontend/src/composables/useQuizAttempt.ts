import { computed, onUnmounted, reactive, ref } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappeMutation, useFrappePostCall } from '@/data'
import { resourceErrorMessage } from '@/utils/resource'
import type { Ref } from 'vue'
import { MAX_OPTIONS } from '@/utils/quizQuestion'
import type {
	AnswerCheck,
	AnswerVerdict,
	QuizQuestionDetails,
	QuizQuestionRow,
	SavedAnswer,
} from '@/types'

type Answer = string | null | undefined

interface Options {
	/** The one localStorage key that holds the draft of this learner's attempt. */
	storageKey: Ref<string>
	questions: Ref<QuizQuestionRow[]>
	questionsByName: Ref<Record<string, QuizQuestionDetails>>
	quizName: () => string | undefined
	/** The quiz checks each answer as it is given. */
	showsAnswers: () => boolean
	onExpire: () => void
}

const emptySelection = (): number[] => Array(MAX_OPTIONS).fill(0)

/** The state of one quiz attempt: its draft answers, where the learner is, and the clock. */
export function useQuizAttempt(options: Options) {
	const { storageKey, questions, questionsByName } = options
	const activeQuestion = ref(0)
	const attemptedQuestions = ref<number[]>([])
	const reviewQuestions = ref<number[]>([])
	// Answered before the page was opened again, so there is nothing left to check in them.
	const answeredEarlier = ref<string[]>([])
	const selectedOptions = ref<number[]>(emptySelection())
	const possibleAnswer = ref<string | null>(null)
	// After Check: 1 a right pick, 2 a right answer not picked, 0 a wrong pick.
	const verdicts = reactive<AnswerVerdict[]>([])
	const timer = ref(0)
	let timerInterval: ReturnType<typeof setInterval> | undefined
	let startedAt: number | null = null

	const currentQuestion = computed(
		() => questions.value[activeQuestion.value - 1]?.question ?? ''
	)
	const details = computed(
		() => questionsByName.value[currentQuestion.value] ?? null
	)

	const draft = {
		read: (): SavedAnswer[] | null =>
			JSON.parse(localStorage.getItem(storageKey.value) ?? 'null'),
		write: (rows: SavedAnswer[]): void =>
			localStorage.setItem(storageKey.value, JSON.stringify(rows)),
		clear: (): void => localStorage.removeItem(storageKey.value),
		/** What the server is sent: only the answers, which it grades itself. */
		json: (): string => localStorage.getItem(storageKey.value) || '[]',
	}

	const getAnswers = (): Answer[] => {
		const question = details.value
		if (!question) return []
		if (question.type != 'Choices') return [possibleAnswer.value]
		return selectedOptions.value.flatMap((picked, index) =>
			picked ? [question[`option_${index + 1}`]] : []
		)
	}

	const saveDraft = (): void => {
		if (!currentQuestion.value) return
		const rows = draft.read() ?? []
		const answer = getAnswers()
		const existing = rows.find(
			(row) => row.question_name == currentQuestion.value
		)
		if (existing) existing.answer = answer
		else rows.push({ question_name: currentQuestion.value, answer })
		draft.write(rows)
	}

	const loadDraft = (): void => {
		const question = details.value
		const saved = draft
			.read()
			?.find((row) => row.question_name == currentQuestion.value)
		if (!question || !saved?.answer.length) return
		if (question.type != 'Choices') {
			possibleAnswer.value = saved.answer[0] ?? null
			return
		}
		for (let i = 1; i <= MAX_OPTIONS; i++) {
			if (saved.answer.includes(question[`option_${i}`]))
				selectedOptions.value[i - 1] = 1
		}
	}

	const clearQuestion = (): void => {
		selectedOptions.value.splice(
			0,
			selectedOptions.value.length,
			...emptySelection()
		)
		verdicts.length = 0
		possibleAnswer.value = null
	}

	/** Moves on to the next question and clears the answer of this one. */
	const advance = (): void => {
		if (activeQuestion.value == questions.value.length) return
		activeQuestion.value++
		clearQuestion()
	}

	const markAnswer = (index: number): void => {
		if (!details.value?.multiple)
			selectedOptions.value.splice(
				0,
				selectedOptions.value.length,
				...emptySelection()
			)
		selectedOptions.value[index - 1] = selectedOptions.value[index - 1] ? 0 : 1
	}

	/** Keeps the answer of the open question in the draft and counts it as attempted. */
	const recordAnswer = (): void => {
		if (!getAnswers().length) return
		if (!attemptedQuestions.value.includes(activeQuestion.value))
			attemptedQuestions.value.push(activeQuestion.value)
		saveDraft()
	}

	const goTo = (questionNumber: number): void => {
		if (questionNumber < 1 || questionNumber > questions.value.length) return
		recordAnswer()
		// The same question: the draft watcher would not reload what clearing removes.
		if (questionNumber == activeQuestion.value) return
		clearQuestion()
		activeQuestion.value = questionNumber
	}

	const markForReview = (checked: boolean, questionNumber: number): void => {
		const others = reviewQuestions.value.filter((num) => num !== questionNumber)
		reviewQuestions.value = checked ? [...others, questionNumber] : others
	}

	const begin = (): void => {
		activeQuestion.value = 1
		startedAt = Date.now()
		draft.clear()
	}

	/** The server kept the answers checked so far, and refuses to check one twice. */
	const resume = (drawn: string[], checked: string[]): void => {
		startedAt = Date.now()
		const saved = (draft.read() ?? []).filter((row) =>
			drawn.includes(row.question_name)
		)
		draft.write(saved)
		answeredEarlier.value = [
			...checked,
			...saved.map((row) => row.question_name),
		]
		questions.value.forEach((row, index) => {
			if (answeredEarlier.value.includes(row.question))
				attemptedQuestions.value.push(index + 1)
		})
		const next = questions.value.findIndex(
			(row) => !answeredEarlier.value.includes(row.question)
		)
		activeQuestion.value = next === -1 ? questions.value.length : next + 1
	}

	const { call: sendCheck, loading: isChecking } = useFrappePostCall<{
		message: AnswerCheck
	}>('lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.check_answer')
	const checkMutation = useFrappeMutation({ run: sendCheck })

	/** Asks the server whether the open question is right, and shows the verdict. */
	const check = (): void => {
		const question = details.value
		const quiz = options.quizName()
		if (isChecking.value || !quiz || !question) return
		const answers = getAnswers()
		if (!answers.length)
			return void toast.warning(__('Please select an option'))
		checkMutation.run(
			{ quiz, question: currentQuestion.value, answers },
			{
				onSuccess({ message: { result, explanations } }) {
					Object.assign(question, explanations)
					if (question.type == 'Choices' && Array.isArray(result)) {
						selectedOptions.value.forEach((picked, index) => {
							verdicts[index] =
								picked || result[index] == 2 ? result[index] : undefined
						})
					} else if (!Array.isArray(result)) {
						verdicts.push(result)
					}
					saveDraft()
					if (!options.showsAnswers()) advance()
				},
				onError(error) {
					toast.error(
						resourceErrorMessage(error, __('Could not check your answer.'))
					)
				},
			}
		)
	}

	const reset = (): void => {
		activeQuestion.value = 0
		clearQuestion()
		attemptedQuestions.value = []
		answeredEarlier.value = []
		reviewQuestions.value = []
		startedAt = null
	}

	const secondsIntoAttempt = (): number | undefined =>
		startedAt === null ? undefined : (Date.now() - startedAt) / 1000

	const stopTimer = (): void => {
		clearInterval(timerInterval)
		timerInterval = undefined
	}

	/** One countdown at a time: a retake or a reused component must not leave two running. */
	const startTimer = (): void => {
		stopTimer()
		timerInterval = setInterval(() => {
			timer.value--
			if (timer.value > 0) return
			stopTimer()
			options.onExpire()
		}, 1000)
	}

	onUnmounted(stopTimer)

	return {
		activeQuestion,
		attemptedQuestions,
		reviewQuestions,
		answeredEarlier,
		selectedOptions,
		possibleAnswer,
		verdicts,
		timer,
		currentQuestion,
		details,
		draft,
		getAnswers,
		check,
		isChecking,
		saveDraft,
		loadDraft,
		clearQuestion,
		advance,
		markAnswer,
		recordAnswer,
		goTo,
		markForReview,
		begin,
		resume,
		reset,
		secondsIntoAttempt,
		startTimer,
		stopTimer,
	}
}
