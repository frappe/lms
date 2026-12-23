type OnboardingUser = { can_manage_learning?: boolean } | null

// The Help panel is for whoever runs the site: system managers and moderators alike.
export function seesOnboarding(user: OnboardingUser | undefined): boolean {
	return Boolean(user?.can_manage_learning)
}
