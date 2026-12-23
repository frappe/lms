/**
 * An AI course has a Content tab like any course. A lesson the author added there is changed
 * there, from the Overview tab too, and a rebuild keeps it. A lesson the plan made is changed on
 * the Content tab as well, in the plan's own fields, and saves on its own.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { routerKey } from 'vue-router'

const state = vi.hoisted(() => ({
	calls: [] as [string, any][],
	noLessons: false,
	dialogs: [] as any[],
	pushes: [] as any[],
	toasts: { error: vi.fn(), success: vi.fn(), info: vi.fn() },
}))

const course = () => ({
	name: 'posh',
	title: 'POSH',
	short_introduction: '',
	ai_goal: 'Know the policy',
	status: 'Ready',
	started: true,
	started_learners: 2,
	uncovered: ['Know the consequences of not following the law'],
	sources: [],
	documents: [],
	files: {},
	lessons: [
		{
			name: 'L1',
			title: 'What counts',
			number: '1-1',
			kind: 'lumi',
			data: {
				points: [
					{ heading: 'Unwelcome is enough', body: 'Intent does not matter.' },
					{ heading: 'It covers wherever', body: 'Offsite too.' },
					{ heading: 'Know the committee', body: 'Four members.' },
				],
			},
		},
		{
			name: 'L2',
			title: 'The policy video',
			kind: 'lesson',
			own: true,
			video: true,
		},
		{
			name: 'L3',
			title: 'Talk to Maya',
			number: '1-3',
			kind: 'roleplay',
			data: { learner_task: 'Help Maya' },
		},
		{
			name: 'L4',
			title: 'POSH check',
			kind: 'quiz',
			course: 'posh',
			quiz: { name: 'QUIZ-1', questions: 5, bank: 16, passing_percentage: 80 },
		},
	],
})

vi.mock('frappe-ui', () => ({
	dialog: { confirm: (options: any) => state.dialogs.push(options) },
	toast: state.toasts,
	Button: {
		props: ['label'],
		emits: ['click'],
		template:
			'<button @click="$emit(\'click\')">{{ label }}<slot name="prefix" /><slot name="icon" /><slot /></button>',
	},
	Tooltip: { template: '<span><slot /></span>' },
	FormControl: {
		props: ['modelValue', 'label', 'description'],
		emits: ['update:modelValue'],
		template:
			'<label>{{ label }} {{ description }}<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" /></label>',
	},
	LoadingIndicator: { template: '<span />' },
}))
import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import AIPlanLessonView from '@/components/Courses/AIPlanLessonView.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'
import { iconOf, subtitleOf } from '@/utils/planLesson'
import { installFrappe, message, methodOf } from './helpers/frappe'

beforeEach(() => {
	installFrappe((req) => {
		state.calls.push([methodOf(req), JSON.parse(req.data || '{}')])
		return message(
			state.noLessons
				? { ...course(), lessons: [], started: false, started_learners: 0 }
				: course()
		)
	})
})

const global = {
	provide: {
		[COURSE_FORM as symbol]: { resource: { doc: reactive({}) } },
		[routerKey as symbol]: { push: (to: any) => state.pushes.push(to) },
	},
	mocks: { __: (globalThis as any).__ },
	stubs: {
		CharacterAvatar: true,
		AddMaterialMenu: true,
		CourseOutline: {
			props: ['courseName', 'editorLinks'],
			template:
				'<div data-testid="outline" :data-course="courseName" :data-editor-links="editorLinks" />',
		},
		MaterialList: true,
		CategoryField: true,
		RichTextField: true,
		RouterLink: {
			props: ['to'],
			template: '<a :data-to="JSON.stringify(to)" v-bind="$attrs"><slot /></a>',
		},
		Quiz: {
			props: { quizName: String, preview: Boolean },
			template:
				'<div data-testid="quiz" :data-preview="preview">{{ quizName }}</div>',
		},
	},
}

const mountPlan = async () => {
	const wrapper = mount(AICoursePlan, {
		props: {
			course: reactive({ data: { name: 'posh' }, reload: vi.fn() }) as any,
		},
		global,
	})
	await flushPromises()
	return wrapper
}

describe('the Overview tab with lessons the author added', () => {
	it('says what an own lesson is', () => {
		const own = course().lessons[1]
		expect(subtitleOf(own)).toBe('Your video lesson')
		expect(iconOf(own)).toBe('lucide-video')
		expect(subtitleOf({ ...own, video: false })).toBe('Your lesson')
	})

	it('lists the lessons in the outline a course page shows, opening each on the Content tab', async () => {
		const wrapper = await mountPlan()
		const outline = wrapper.find('[data-testid="outline"]')
		expect(outline.attributes('data-course')).toBe('posh')
		expect(outline.attributes('data-editor-links')).toBeDefined()
		// No pencil or trash: a lesson is changed and removed on the Content tab.
		expect(wrapper.find('button[aria-label^="Change "]').exists()).toBe(false)
		expect(wrapper.find('button[aria-label^="Remove "]').exists()).toBe(false)
	})

	it('names the parts of the goal the material has nothing on', async () => {
		const wrapper = await mountPlan()
		const note = wrapper.find('[data-testid="uncovered"]')
		expect(note.text()).toContain('Not in your material')
		expect(note.text()).toContain(
			'Know the consequences of not following the law'
		)
	})

	it('drafts a first plan without a warning: it replaces nothing', async () => {
		state.noLessons = true
		const dialogs = state.dialogs.length
		try {
			const wrapper = await mountPlan()
			await wrapper.find('[data-testid="rebuild"]').trigger('click')
			await flushPromises()
			expect(state.dialogs).toHaveLength(dialogs)
			expect(state.calls.map(([method]) => method)).toContain(
				'lms.lms.ai.api.draft_plan'
			)
		} finally {
			state.noLessons = false
		}
	})

	it('warns that a rebuild writes every AI lesson again and resets progress', async () => {
		const wrapper = await mountPlan()
		await wrapper.find('[data-testid="rebuild"]').trigger('click')
		const dialog = state.dialogs.at(-1)
		expect(dialog.title).toBe('Rebuild and reset progress?')
		expect(dialog.message).toContain(
			'Every AI lesson is written again, and changes made to them are lost.'
		)
		expect(dialog.message).toContain("2 learners' progress is reset")
		expect(dialog.message).toContain('The lesson you added stays.')
	})
})

const mountLesson = async (lessonName: string) => {
	const wrapper = mount(AIPlanLessonView, {
		props: { courseName: 'posh', lessonName },
		global: {
			...global,
			stubs: { ...global.stubs, KeyIdeasEditor: KeyIdeasStub },
		},
	})
	await flushPromises()
	state.calls.length = 0
	return wrapper
}

const KeyIdeasStub = {
	props: ['points'],
	emits: ['update:points'],
	template:
		'<div><ol><li v-for="p in points" :key="p.heading">{{ p.heading }}</li></ol><button data-testid="rename-first" @click="points[0].heading = \'Unwelcome counts\'" /></div>',
}

const buttonNamed = (wrapper: any, name: string) =>
	wrapper.findAll('button').find((b: any) => b.text() === name)

const saveSettles = async () => {
	await vi.advanceTimersByTimeAsync(1000)
	await flushPromises()
}

describe('a plan lesson on the Content tab', () => {
	it('says what Lumi teaches, links to Student View, and saves a change on its own', async () => {
		vi.useFakeTimers()
		const wrapper = await mountLesson('L1')
		expect(
			(
				wrapper.find('[data-testid="plan-lesson-title"]')
					.element as HTMLInputElement
			).value
		).toBe('What counts')
		const ideas = wrapper.find('[data-testid="key-ideas"]')
		expect(ideas.text()).toContain('What Lumi teaches')
		expect(ideas.text()).toContain('Unwelcome is enough')
		expect(
			JSON.parse(
				wrapper.find('[data-testid="try-student-view"]').attributes('data-to')!
			)
		).toEqual({
			name: 'Lesson',
			params: { courseName: 'posh', chapterNumber: '1', lessonNumber: '1' },
			query: { studentView: 1 },
		})
		// Nothing is sent until something changes.
		await saveSettles()
		expect(state.calls).toEqual([])

		await wrapper.find('[data-testid="rename-first"]').trigger('click')
		await wrapper
			.find('[data-testid="plan-lesson-title"]')
			.setValue('What counts as harassment')
		await saveSettles()
		expect(state.calls).toHaveLength(1)
		const [method, args] = state.calls[0]
		expect(method).toBe('lms.lms.ai.api.save_ai_lesson')
		expect(args.title).toBe('What counts as harassment')
		expect(args.data.points.map((p: any) => p.heading)).toEqual([
			'Unwelcome counts',
			'It covers wherever',
			'Know the committee',
		])
		vi.useRealTimers()
	})

	it('does not send a lesson without a title, and says why', async () => {
		vi.useFakeTimers()
		const wrapper = await mountLesson('L1')
		await wrapper.find('[data-testid="plan-lesson-title"]').setValue('  ')
		await saveSettles()
		expect(state.calls).toEqual([])
		expect(wrapper.find('[data-testid="save-state"]').text()).toBe(
			'A lesson needs a title'
		)
		vi.useRealTimers()
	})

	it('changes a role-play in its own fields', async () => {
		vi.useFakeTimers()
		const wrapper = await mountLesson('L3')
		expect(wrapper.text()).toContain('Their task')
		const task = wrapper
			.findAll('label')
			.find((l) => l.text().startsWith('Their task'))!
		await task.find('input').setValue('Help Maya file it')
		await saveSettles()
		expect(state.calls.at(-1)![1].data.learner_task).toBe('Help Maya file it')
		expect(wrapper.text()).toContain('Try it in Student View')
		vi.useRealTimers()
	})

	it('shows a check as the quiz itself, as a normal lesson shows its quiz', async () => {
		const wrapper = await mountLesson('L4')
		expect(wrapper.find('[data-testid="quiz"]').text()).toBe('QUIZ-1')
		// The author's own try writes no attempt.
		expect(
			wrapper.find('[data-testid="quiz"]').attributes('data-preview')
		).toBe('true')
		expect(wrapper.text()).not.toContain('Student View')
		// The card names the quiz, its questions and pass mark, so there is no title above it.
		expect(wrapper.text()).not.toContain('pass at 80%')
		expect(wrapper.find('[data-testid="plan-lesson-title"]').exists()).toBe(
			false
		)
	})

	it('saves how many questions each learner gets, out of the bank', async () => {
		vi.useFakeTimers()
		const wrapper = await mountLesson('L4')
		expect(wrapper.text()).toContain('Out of 16 in the bank')
		await wrapper.find('input[value="5"]').setValue('10')
		await saveSettles()
		expect(state.calls.at(-1)).toEqual([
			'lms.lms.ai.api.save_ai_check',
			{ lesson: 'L4', title: 'POSH check', questions: 10 },
		])

		// More than the bank holds is not sent.
		state.calls.length = 0
		await wrapper.find('input[value="10"]').setValue('17')
		await saveSettles()
		expect(state.calls).toEqual([])
		// and the page says why, instead of dropping it without a word.
		expect(wrapper.find('[data-testid="save-state"]').text()).toBe(
			'Choose between 1 and 16 questions'
		)
		vi.useRealTimers()
	})

	it('shows the new questions once they are written again', async () => {
		const wrapper = await mountLesson('L4')
		const before = wrapper.find('[data-testid="quiz"]').element
		window.dispatchEvent(
			new CustomEvent('lms:check-rewritten', {
				detail: { course: 'posh', lesson: 'L4' },
			})
		)
		await flushPromises()
		expect(state.calls.map(([method]) => method)).toContain(
			'lms.lms.ai.api.get_ai_course'
		)
		expect(wrapper.find('[data-testid="quiz"]').element).not.toBe(before)
	})

	it('writes the questions again only after the author confirms', async () => {
		vi.useFakeTimers()
		const wrapper = await mountLesson('L4')
		await buttonNamed(wrapper, 'Write them again').trigger('click')
		expect(state.calls).toEqual([])
		expect(wrapper.text()).toContain('This replaces all 16 questions.')

		await buttonNamed(wrapper, 'Replace them').trigger('click')
		await flushPromises()
		expect(state.calls[0]).toEqual([
			'lms.lms.ai.api.rewrite_check_questions',
			{ lesson: 'L4' },
		])
		expect(state.toasts.info).toHaveBeenCalledWith(
			'Writing new questions',
			expect.objectContaining({ duration: 6000 })
		)
		vi.useRealTimers()
	})
})
