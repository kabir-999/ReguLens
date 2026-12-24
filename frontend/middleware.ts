import { NextResponse, type NextRequest } from "next/server";

/** The only signed-in page: the regulatory assistant (chatbot). */
export const HOME = "/app/assistant";

/**
 * Routing for the chatbot-only app:
 *   /            -> the assistant when signed in, otherwise /login
 *   /app/...     -> /login when signed out; any page other than the assistant -> the assistant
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
    url.search = `?next=${encodeURIComponent(pathname.startsWith(HOME) ? pathname + search : HOME)}`;
    return NextResponse.redirect(url);
  }
  if (pathname !== HOME && !pathname.startsWith(`${HOME}/`)) {
    url.pathname = HOME;
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = { matcher: ["/", "/app/:path*"] };
