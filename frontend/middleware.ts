import { NextResponse, type NextRequest } from "next/server";

/**
 * Optimistic route gate: unauthenticated visitors to /app are sent to /login.
 * The authoritative check is server-side (app/app/layout.tsx -> /api/auth/me) and every API call
 * is independently authorized by the backend.
 */
export function middleware(req: NextRequest) {
  const hasSession = req.cookies.has("regulens_session");
  const { pathname, search } = req.nextUrl;
  if (pathname.startsWith("/app") && !hasSession) {
    const url = req.nextUrl.clone();
    url.pathname = "/login";
    url.search = `?next=${encodeURIComponent(pathname + search)}`;
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = { matcher: ["/app/:path*"] };
