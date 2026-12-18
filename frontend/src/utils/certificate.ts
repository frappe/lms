/** A certificate's PDF, rendered with the certificate's own template. */
export const certificateUrl = (certificate: string): string =>
	`/certificate?certificate_id=${encodeURIComponent(certificate)}`
