import { CAST_NAMES, TUTOR_NAME, isCastKey } from '@/utils/characters'
import type { CharacterKey } from '@/utils/characters'

/** A lesson of an AI course as get_ai_course lists it. `own` marks one the author added. */
export type PlanLesson = Record<string, any>

/** The kinds of lesson the plan makes, which the plan's dialog changes and a rebuild redrafts. */
export const PLAN_LESSON_ICONS = [
	'icon-lumi',
	'icon-roleplay',
	'icon-scenario',
	'icon-check',
	'icon-finish',
]

export const avatarOf = (lesson: PlanLesson): CharacterKey | null => {
	if (lesson.kind === 'lumi') return 'lumi'
	if (lesson.kind === 'roleplay' && isCastKey(lesson.data?.cast))
		return lesson.data.cast
	return null
}

export const iconOf = (lesson: PlanLesson): string => {
	if (lesson.own) return lesson.video ? 'lucide-video' : 'lucide-file-text'
	return (
		{
			quiz: 'lucide-circle-check',
			scenario: 'lucide-signpost',
			finish: 'lucide-flag',
			roleplay: 'lucide-messages-square',
		}[lesson.kind as string] || 'lucide-file-text'
	)
}

export const subtitleOf = (lesson: PlanLesson): string => {
	const data = lesson.data || {}
	const minutes = data.minutes ? __('{0} min').format(data.minutes) : ''
	if (lesson.own)
		return lesson.video ? __('Your video lesson') : __('Your lesson')
	if (lesson.kind === 'lumi')
		return [
			__('Lesson with {0}').format(TUTOR_NAME),
			(data.points || []).length === 1
				? __('1 key idea')
				: __('{0} key ideas').format((data.points || []).length),
			minutes,
		]
			.filter(Boolean)
			.join(' · ')
	if (lesson.kind === 'roleplay') {
		const name = isCastKey(data.cast) ? CAST_NAMES[data.cast] : data.character
		return [
			name ? __('Role-play with {0}').format(name) : __('Role-play'),
			data.exchanges ? __('{0} replies').format(data.exchanges) : '',
			__('pass at {0}%').format(data.pass_mark || 70),
		]
			.filter(Boolean)
			.join(' · ')
	}
	if (lesson.kind === 'scenario')
		return [__('Scenario'), minutes].filter(Boolean).join(' · ')
	if (lesson.kind === 'quiz')
		return __('Quiz · {0} questions · pass at {1}%').format(
			lesson.quiz?.questions,
			lesson.quiz?.passing_percentage
		)
	return __('How it went, and what is left')
}
