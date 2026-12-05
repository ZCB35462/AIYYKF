/** Normalize a version label even when the source already includes a `v`.
 *
 * Document versions in the enterprise pack are stored as `v1.4`; metric
 * semvers are stored as `1.0.0`. A single shared formatter prevents the UI
 * from showing `vv1.4` or `v 1.4`.
 */
export function versionLabel(value: string | null | undefined): string {
  const text = String(value ?? "").trim();
  if (!text) return "";
  const body = text.replace(/^v+/i, "");
  return body ? `v${body}` : "";
}

export function versionBody(value: string | null | undefined): string {
  return versionLabel(value).replace(/^v/i, "");
}
