// A form left open while the server's values change under it (the email and address the server fills in just after
// conversion, or a save landing): each field the person has not touched takes the new value, and those that were empty
// and now have one are reported as filled for them. What the person typed is never replaced.
export function takeServerValues(form: Record<string, string>, was: Record<string, string>, now: Record<string, string>) {
  const untouched = (k: string) => form[k] === was[k]
  return {
    form: Object.fromEntries(Object.keys(now).map((k) => [k, untouched(k) ? now[k] : form[k]])),
    filled: Object.keys(now).filter((k) => untouched(k) && !was[k] && now[k]),
  }
}
