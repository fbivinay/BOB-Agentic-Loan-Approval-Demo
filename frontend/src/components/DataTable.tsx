import { Inbox } from 'lucide-react'
import { EmptyState } from '@/components/EmptyState'
import { memo, useCallback, useEffect, useRef, useState, type ReactElement, type ReactNode } from 'react'
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type Row as TableRow,
  type SortingState,
} from '@tanstack/react-table'
import { ArrowDown, ArrowUp, ChevronsUpDown } from 'lucide-react'
import { cn } from '@/lib/utils'

interface Props<T> {
  columns: ColumnDef<T, any>[]
  rows: T[] | undefined
  loading?: boolean
  skeletonRows?: number
  empty?: ReactNode
  onRowClick?: (row: T) => void
  initialSorting?: SortingState
  /** Adds an "SL No." column numbering the rows in the order shown (it follows sorting). */
  serial?: boolean
}

export function DataTable<T>({
  columns,
  rows,
  loading = rows === undefined,
  skeletonRows = 6,
  empty,
  onRowClick,
  initialSorting = [],
  serial = false,
}: Props<T>) {
  const [sorting, setSorting] = useState<SortingState>(initialSorting)

  const data = rows ?? []
  const table = useReactTable({
    data,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  })

  // A long list is drawn a slice per frame: the first rows show at once and the page stays responsive while the rest fill in
  // (a thousand rows in one go froze the screen). Rows are memoised, so each frame draws only its new slice.
  const all = table.getRowModel().rows
  const [drawn, setDrawn] = useState(SLICE)
  useEffect(() => {
    if (drawn >= all.length) return
    const id = requestAnimationFrame(() => setDrawn((n) => n + SLICE))
    return () => cancelAnimationFrame(id)
  }, [drawn, all.length])
  // One click handler for every row whatever the page passes, so a re-render of the page does not re-draw every row.
  const clickRef = useRef(onRowClick)
  clickRef.current = onRowClick
  const click = useCallback((r: T) => clickRef.current?.(r), [])

  // Columns may fix their share of the width with `meta: { width: '25%' }`, so tables stacked on
  // one page line up. Without any, the browser sizes columns to their content as before.
  const widthOf = (def: ColumnDef<T, any>) => (def.meta as { width?: string } | undefined)?.width
  const fixed = columns.some(widthOf)

  // An empty table never shows bare headers: a short line says why there is nothing.
  if (!loading && data.length === 0) {
    return (
      <div className="data-table-wrap">
        {empty === undefined || typeof empty === 'string' ? <EmptyState icon={Inbox} line={empty ?? 'Nothing to show yet.'} /> : empty}
      </div>
    )
  }

  return (
    <div className="data-table-wrap">
      <table className={cn('data-table', fixed && 'table-fixed')}>
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {serial && <th className="w-16 whitespace-nowrap">SL No.</th>}
              {group.headers.map((header) => {
                const sortable = header.column.getCanSort()
                const dir = header.column.getIsSorted()
                return (
                  <th key={header.id} style={{ width: widthOf(header.column.columnDef) }} aria-sort={dir === 'asc' ? 'ascending' : dir === 'desc' ? 'descending' : undefined}>
                    {header.isPlaceholder ? null : sortable ? (
                      <button
                        type="button"
                        onClick={header.column.getToggleSortingHandler()}
                        className="inline-flex items-center gap-1 hover:text-ink"
                      >
                        {flexRender(header.column.columnDef.header, header.getContext())}
                        {dir === 'asc' ? (
                          <ArrowUp className="size-3" />
                        ) : dir === 'desc' ? (
                          <ArrowDown className="size-3" />
                        ) : (
                          <ChevronsUpDown className="size-3 opacity-40" />
                        )}
                      </button>
                    ) : (
                      flexRender(header.column.columnDef.header, header.getContext())
                    )}
                  </th>
                )
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {loading
            ? Array.from({ length: skeletonRows }).map((_, i) => (
                <tr key={i}>
                  {serial && <td><div className="skel h-3.5 w-6" /></td>}
                  {columns.map((_c, j) => (
                    <td key={j}>
                      <div className="skel h-3.5 w-full max-w-[140px]" />
                    </td>
                  ))}
                </tr>
              ))
            : (all.length > drawn ? all.slice(0, drawn) : all).map((row, i) => (
                <Row key={row.id} row={row} n={i + 1} serial={serial} onRowClick={onRowClick ? click : undefined} columns={columns} />
              ))}
        </tbody>
      </table>
    </div>
  )
}

const SLICE = 120

// `columns` is not read here: it is in the props so that new column definitions (cells that read page state) re-draw the row.
type RowProps<T> = { row: TableRow<T>; n: number; serial: boolean; onRowClick?: (row: T) => void; columns: ColumnDef<T, any>[] }

const Row = memo(function Row<T>({ row, n, serial, onRowClick }: RowProps<T>) {
  return (
    <tr onClick={onRowClick ? () => onRowClick(row.original) : undefined} className={cn(onRowClick && 'cursor-pointer')}>
      {serial && <td className="text-xs tabular-nums text-muted-foreground">{n}</td>}
      {row.getVisibleCells().map((cell) => (
        <td key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>
      ))}
    </tr>
  )
}) as <T>(props: RowProps<T>) => ReactElement
