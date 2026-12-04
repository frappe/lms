type OnboardingUser = {
	is_system_manager?: boolean
	is_moderator?: boolean
} | null

// The Help panel is for whoever runs the site: system managers and moderators alike.
export function seesOnboarding(user: OnboardingUser | undefined): boolean {
	return Boolean(user?.is_system_manager || user?.is_moderator)
}
