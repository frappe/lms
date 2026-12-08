import { ref } from 'vue'
import { call, createResource } from 'frappe-ui'
import { toggleRowField } from '@/components/Settings/rowActions'
import { useSettings } from '@/stores/settings'
import { usersStore } from '@/stores/user'

export interface BuiltinEmbed {
	key: string
	enabled: boolean | 0 | 1
	lessons: number
}

export interface TrustedEmbed {
	name?: string
	title: string
	url_pattern: string
	enabled: boolean | 0 | 1
	lessons?: number
}

export interface EmbedSettings {
	builtin: BuiltinEmbed[]
	trusted: TrustedEmbed[]
}

/** Read through the store lazily: pinia installs after this module loads. */
export const canManageLessonEmbeds = (): boolean => {
	const user = usersStore().userResource?.data
	return Boolean(user?.is_moderator || user?.is_system_manager)
}

const toTrustedRow = ({ name, title, url_pattern, enabled }: TrustedEmbed) => ({
	...(name ? { name } : {}),
	title,
	url_pattern,
	enabled: Boolean(enabled),
})

/** Embed settings and the writes on them; every write posts the full state. */
export function useLessonEmbeds() {
	const resource = createResource<EmbedSettings | null>({
		url: 'lms.lms.embeds.get_embed_settings',
		method: 'GET',
		auto: true,
	})

	// Writes post the full state, so the page locks until each one lands.
	const saving = ref(false)

	async function save(builtin: BuiltinEmbed[], trusted: TrustedEmbed[]) {
		saving.value = true
		try {
			const data: EmbedSettings = await call(
				'lms.lms.embeds.save_embed_settings',
				{
					disabled_services: builtin
						.filter((embed) => !embed.enabled)
						.map((embed) => embed.key),
					trusted_embeds: trusted.map(toTrustedRow),
				}
			)
			resource.setData(data)
			useSettings().settings.reload()
			return data
		} finally {
			saving.value = false
		}
	}

	const saveCurrent = () =>
		save(resource.data?.builtin ?? [], resource.data?.trusted ?? [])

	const toggle = toggleRowField(saveCurrent, 'Could not update lesson embeds')

	/** Flips `rows` as one switch: the first row carries the rollback and toast. */
	const toggleBuiltin = (
		[first, ...linked]: BuiltinEmbed[],
		value: boolean
	) => {
		const write = async () => {
			const previous = linked.map((row) => row.enabled)
			linked.forEach((row) => (row.enabled = value ? 1 : 0))
			try {
				return await saveCurrent()
			} catch (error) {
				linked.forEach((row, index) => (row.enabled = previous[index]))
				throw error
			}
		}
		return toggleRowField(write, 'Could not update lesson embeds')(first, value)
	}

	/** Adds `embed`, or replaces the row at `index`. Rejects for the dialog to show. */
	const saveTrusted = (embed: TrustedEmbed, index?: number) => {
		const trusted = [...(resource.data?.trusted ?? [])]
		if (index === undefined) trusted.push(embed)
		else trusted.splice(index, 1, embed)
		return save(resource.data?.builtin ?? [], trusted)
	}

	const deleteTrusted = (index: number) =>
		save(
			resource.data?.builtin ?? [],
			(resource.data?.trusted ?? []).filter((_, position) => position !== index)
		)

	return { resource, saving, toggle, toggleBuiltin, saveTrusted, deleteTrusted }
}
