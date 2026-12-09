export interface TrialFeedbackReason {
	/** Stable key sent to Pulse, so rewording a label keeps the data comparable */
	value: string
	label: string
	/** Picking it asks what went wrong, for Frappe support */
	reportsIssue?: boolean
}

export interface TrialFeedbackContent {
	title: string
	description: string
	reasons: TrialFeedbackReason[]
	issueTitle: string
	issuePlaceholder: string
	issueHint: string
	issueSubmitLabel: string
	supportLinkLabel: string
	notePlaceholder: string
	contactLabel: string
	contactHint: string
	submitLabel: string
	thanksTitle: string
	thanksDescription: string
	thanksContactDescription: string
	thanksIssueDescription: string
}

export function trialFeedbackContent(): TrialFeedbackContent {
	return {
		title: __('What would help you decide?'),
		description: __('Pick all that apply.'),
		reasons: [
			{
				value: 'something_broke',
				label: __("Something didn't work"),
				reportsIssue: true,
			},
			{
				value: 'missing_feature',
				label: __('Missing a feature or integration'),
			},
			{ value: 'course_setup', label: __('Building courses takes too long') },
			{
				value: 'content_import',
				label: __('Need to move courses from another platform'),
			},
			{ value: 'payments', label: __("Can't sell courses the way we need") },
			{ value: 'learner_adoption', label: __("Learners aren't using it yet") },
			{ value: 'pricing', label: __("Pricing isn't clear") },
			{
				value: 'comparing',
				label: __('Still comparing with other learning platforms'),
			},
		],
		issueTitle: __('What went wrong?'),
		issuePlaceholder: __(
			'Describe what happened. Paste screenshots if they help.'
		),
		issueHint: __("We'll email this to Frappe support with your site details."),
		issueSubmitLabel: __('Send to support'),
		supportLinkLabel: __('Report it to Frappe support'),
		notePlaceholder: __('Anything else?'),
		contactLabel: __('Ask Frappe to contact us about plans'),
		contactHint: __("We'll email your Frappe Cloud account address."),
		submitLabel: __('Send feedback'),
		thanksTitle: __('Thanks, that helps'),
		thanksDescription: __('The Learning team reads every note.'),
		thanksContactDescription: __(
			'Someone from Frappe will reach out about plans.'
		),
		thanksIssueDescription: __(
			'Frappe support will email you to follow up and help fix it.'
		),
	}
}
