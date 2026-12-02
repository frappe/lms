/**
 * A certificate's PDF. `/certificate` picks the certificate's template; the
 * `/courses/<course>/<id>` route it once had is shadowed by the `/courses/*`
 * redirect to the course list.
 */
export const certificateUrl = (certificate: string): string =>
	`/certificate?certificate_id=${encodeURIComponent(certificate)}`
