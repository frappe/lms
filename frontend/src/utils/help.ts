import { ref } from 'vue'

// The Help panel the sidebar opens: Learning's help articles, each a page of its docs.
export const helpOpen = ref(false)

export const DOCS_LINK = 'https://docs.frappe.io/learning'

export type HelpArticle = {
	title: string
	subArticles: { name: string; title: string }[]
}

export const HELP_ARTICLES: HelpArticle[] = [
	{
		title: __('Introduction'),
		subArticles: [
			{ name: 'introduction', title: __('Introduction') },
			{ name: 'setting-up', title: __('Setting up') },
		],
	},
	{
		title: __('Creating a course'),
		subArticles: [
			{ name: 'create-a-course', title: __('Create a course') },
			{ name: 'add-a-chapter', title: __('Add a chapter') },
			{
				name: 'course-creation/adding-a-lesson/adding-simple-content',
				title: __('Add a lesson'),
			},
		],
	},
	{
		title: __('Creating a batch'),
		subArticles: [
			{ name: 'create-a-batch', title: __('Create a batch') },
			{ name: 'create-a-live-class', title: __('Create a live class') },
		],
	},
	{
		title: __('Learning Paths'),
		subArticles: [{ name: 'add-a-program', title: __('Add a program') }],
	},
	{
		title: __('Assessments'),
		subArticles: [
			{ name: 'quizzes', title: __('Quizzes') },
			{ name: 'assignments', title: __('Assignments') },
		],
	},
	{
		title: __('Certification'),
		subArticles: [
			{ name: 'issue-a-certificate', title: __('Issue a Certificate') },
			{
				name: 'custom-certificate-templates',
				title: __('Custom Certificate Templates'),
			},
		],
	},
	{
		title: __('Monetization'),
		subArticles: [
			{
				name: 'setting-up-payment-gateway',
				title: __('Setting up payment gateway'),
			},
		],
	},
	{
		title: __('Settings'),
		subArticles: [{ name: 'roles', title: __('Roles') }],
	},
]
