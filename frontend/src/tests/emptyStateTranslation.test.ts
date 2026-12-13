import { afterEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import '@/translation'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'

afterEach(() => {
	delete (window as any).translatedMessages
})

// #2857: callers pass an English plural as the name, and it went into the
// translated sentence as is: «Ningún Courses encontrado».
describe('an empty list', () => {
	it('names what it lists in the learner language', () => {
		;(window as any).translatedMessages = {
			Courses: 'Cursos',
			'No {0} Found': 'No se encontraron {0}',
			'There are no {0} currently. Keep an eye out, fresh learning experiences are on the way!':
				'No hay {0} por ahora.',
		}

		const wrapper = mount(EmptyStateLayout, { props: { name: 'Courses' } })

		expect(wrapper.text()).toContain('No se encontraron Cursos')
		expect(wrapper.text()).toContain('No hay cursos por ahora.')
	})
})
