import { redirect } from "next/navigation";

// V0/V1: the chat at /ask is the home screen. Signed-out visitors are sent to sign-in by
// the proxy before this runs.
export default function RedirectToChat(): never {
  redirect("/ask");
}
