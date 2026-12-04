import type { CSSProperties, ReactNode } from 'react'
import { Sparkles } from 'lucide-react'
import { Label } from '@/components/ui/label'

// Native <select> styled like the shadcn Input — no extra popover logic needed for short lists.
// The browser's own arrow hugs the edge, so `.select-chevron` (index.css) draws one with the same inset as the text.
export const selectClass =
  'select-chevron h-8 w-full appearance-none truncate rounded-lg border border-input bg-transparent pr-8 pl-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50'

// `fill`: the app is filling this field in for the user (see .field-control in index.css). 'loading' shimmers it while the answer
// is fetched; 'filled' writes the value in, `order` places it in the cascade, and a spark stays by the label until the user edits it.
export function Field({ label, htmlFor, children, hint, fill, order = 0 }: {
  label: string; htmlFor: string; children: ReactNode; hint?: ReactNode; fill?: 'loading' | 'filled'; order?: number
}) {
  return (
    <div className="space-y-1.5" data-fill={fill} style={fill && ({ '--fill-i': order } as CSSProperties)}>
      <Label htmlFor={htmlFor}>{label}{fill === 'filled' && <Sparkles className="fill-spark size-3 text-brand" aria-hidden="true" />}</Label>
      <div className="field-control">{children}</div>
      {hint && <div className="text-xs text-muted-foreground">{hint}</div>}
    </div>
  )
}
