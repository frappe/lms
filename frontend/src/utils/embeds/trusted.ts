import { BUILTIN_PROVIDERS, hasBuiltinEmbedUrl } from '@/utils/embeds/providers'

export interface EmbedConfig {
	disabled_services: string[]
	trusted_patterns: string[]
}

export type PasteOutcome =
	| { kind: 'builtin'; service: string }
	| { kind: 'trusted'; embed: string }
	| { kind: 'blocked'; label: string }
	| { kind: 'none' }

interface UrlParts {
	scheme: string
	host: string
	port: string
	path: string
	hasUserinfo: boolean
}

const URL_SHAPE = /^([A-Za-z][A-Za-z0-9+.-]*):\/\/([^/?#]*)([^?#]*)/
const FORBIDDEN_CHARACTERS = /[\\\s\p{C}\p{Z}]/u

// Mirrors is_unambiguous_url in lms/lms/embeds.py; checked on the raw string
// because URL() silently normalises what these checks reject.
function splitUrl(url: string): UrlParts | null {
	if (typeof url !== 'string' || FORBIDDEN_CHARACTERS.test(url)) return null
	const match = URL_SHAPE.exec(url)
	if (!match) return null
	const [, scheme, netloc, path] = match
	const hostAndPort = netloc.slice(netloc.lastIndexOf('@') + 1)
	const portStart = hostAndPort.indexOf(':')
	return {
		scheme: scheme.toLowerCase(),
		host: (portStart < 0
			? hostAndPort
			: hostAndPort.slice(0, portStart)
		).toLowerCase(),
		port: portStart < 0 ? '' : hostAndPort.slice(portStart + 1),
		path,
		hasUserinfo: netloc.includes('@'),
	}
}

function isUnambiguousPath(path: string): boolean {
	if (path.toLowerCase().includes('%2e')) return false
	return !path.split('/').some((segment) => segment === '.' || segment === '..')
}

function hostMatches(patternHost: string, host: string): boolean {
	if (!patternHost) return false
	if (!patternHost.startsWith('*.')) return host === patternHost
	const suffix = patternHost.slice(1)
	return host.endsWith(suffix) && host.length > suffix.length
}

function pathMatches(patternPath: string, path: string): boolean {
	const escaped = patternPath
		.split('*')
		.map((part) => part.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&'))
		.join('.*')
	return new RegExp(`^(?:${escaped})$`).test(path)
}

export function patternMatches(pattern: string, url: string): boolean {
	const target = splitUrl(url)
	const rule = splitUrl(pattern)
	if (!target || !rule || target.hasUserinfo || !isUnambiguousPath(target.path))
		return false
	if (target.scheme !== 'https' || target.port || !target.host) return false
	return (
		hostMatches(rule.host, target.host) &&
		pathMatches(rule.path || '/', target.path || '/')
	)
}

export function extractIframeSrc(text: string): string | null {
	const parsed = new DOMParser().parseFromString(text, 'text/html')
	return (
		parsed.querySelector('iframe[src]')?.getAttribute('src')?.trim() ?? null
	)
}

function matchesTrusted(url: string, config: EmbedConfig): boolean {
	return config.trusted_patterns.some((pattern) => patternMatches(pattern, url))
}

export function isEmbedEnabled(
	data: { service?: string; embed?: string },
	config: EmbedConfig,
): boolean {
	const service = data.service as string
	if (BUILTIN_PROVIDERS.some((provider) => provider.key === service))
		return (
			!config.disabled_services.includes(service) &&
			hasBuiltinEmbedUrl(service, data.embed)
		)
	if (data.service === 'trusted' && typeof data.embed === 'string')
		return matchesTrusted(data.embed, config)
	return false
}

// The link itself, or the src of pasted iframe code.
export function getPastedUrl(text: string): string | null {
	const trimmed = text.trim()
	return /<iframe/i.test(trimmed) ? extractIframeSrc(trimmed) : trimmed
}

export function getPasteOutcome(
	text: string,
	config: EmbedConfig,
): PasteOutcome {
	const url = getPastedUrl(text)
	if (!url) return { kind: 'none' }
	for (const provider of BUILTIN_PROVIDERS) {
		const regex =
			provider.service === true ? provider.pasteRegex : provider.service.regex
		if (!regex?.test(url)) continue
		if (config.disabled_services.includes(provider.key))
			return { kind: 'blocked', label: provider.label }
		return { kind: 'builtin', service: provider.key }
	}
	return matchesTrusted(url, config)
		? { kind: 'trusted', embed: url }
		: { kind: 'none' }
}
