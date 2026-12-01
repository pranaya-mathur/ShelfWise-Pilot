/** Build an unsigned JWT-shaped string for tests (only the payload `exp` matters to the client). */
export function makeJwt(expSecondsFromNow: number | null, now = Date.now()): string {
  const b64 = (obj: unknown) =>
    btoa(JSON.stringify(obj)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const payload: Record<string, unknown> = { sub: "user-1" };
  if (expSecondsFromNow !== null) payload.exp = Math.floor(now / 1000) + expSecondsFromNow;
  return `${b64({ alg: "HS256", typ: "JWT" })}.${b64(payload)}.sig`;
}
