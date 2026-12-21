import { useSettings } from '@/stores/settings'
import type { EmbedConfig } from '@/utils/embeds/trusted'

/** Embed settings from LMS Settings; built-ins on and nothing trusted until loaded. */
export function getEmbedConfig(): EmbedConfig {
	const embeds = useSettings().settings.data?.embeds
	return {
		disabled_services: embeds?.disabled_services ?? [],
		trusted_patterns: embeds?.trusted_patterns ?? [],
	}
}

/** Waits for settings so an editor never renders with the defaults first. */
export async function loadEmbedConfig(): Promise<EmbedConfig> {
	const { settings } = useSettings()
	// A cached copy can fill settings.data while the fresh fetch is in flight.
	if (settings.loading || !settings.data) {
		try {
			await (settings.promise ?? settings.reload())
		} catch {
			// The resource reports its own error; lessons still render with defaults.
		}
	}
	return getEmbedConfig()
}
