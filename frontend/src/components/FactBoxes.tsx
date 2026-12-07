/** Label and value pairs as a table of boxes, four to a row. */
export function FactBoxes({ boxes }: { boxes: [string, string][] }) {
  return (
    <dl className="grid grid-cols-4 gap-px overflow-hidden rounded-xl border border-line bg-line">
      {boxes.map(([label, value]) => (
        <div key={label} className="bg-white px-4 py-3">
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="mt-0.5 text-base font-semibold tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  )
}
