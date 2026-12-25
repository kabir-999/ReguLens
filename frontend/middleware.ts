import { NextResponse, type NextRequest } from "next/server";

/** Signed-in pages: the home page (what the assistant covers) and the chat. */
export const HOME = "/app";
export const CHAT = "/app/assistant";
export const SECURITY = "/app/security";

export function isAppPage(pathname: string): boolean {
  return pathname === HOME || pathname === CHAT || pathname === SECURITY || pathname.startsWith(`${CHAT}/`);
}

/**
 * Routing:
 *   /            -> home when signed in, otherwise /login
 *   /app/...     -> /login when signed out; anything but home or the chat -> home
 * This is an optimistic gate on the cookie's presence. The authoritative check is server-side
 * (app/app/layout.tsx -> /api/auth/me) and every API call is independently authorized by the backend.
 */
export function middleware(req: NextRequest) {
  const hasSession = req.cookies.has("regulens_session");
  const { pathname, search } = req.nextUrl;
  const url = req.nextUrl.clone();
  url.search = "";

  if (pathname === "/") {
    url.pathname = hasSession ? HOME : "/login";
    return NextResponse.redirect(url);
  }
  if (!hasSession) {
    url.pathname = "/login";
    url.search = `?next=${encodeURIComponent(isAppPage(pathname) ? pathname + search : HOME)}`;
    return NextResponse.redirect(url);
  }
  if (!isAppPage(pathname)) {
    url.pathname = HOME;
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = { matcher: ["/", "/app/:path*"] };
