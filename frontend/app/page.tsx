import { redirect } from "next/navigation";

// The middleware sends "/" to the assistant (signed in) or /login; this is the fallback.
export default function Home() {
  redirect("/login");
}
