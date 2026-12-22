import { useMutation } from '@tanstack/react-query'
import { Download, LoaderCircle } from 'lucide-react'

import { apiFile } from '../api/client'
import { selectionParams, type Selection } from '../api/dashboard'
import type { Summary } from '../api/insights'
import { buttonClass } from './button'

type ExportProps = { format: 'PDF'; summary: Summary } | { format: 'XLSX'; filters: Selection }

async function download(props: ExportProps) {
  const pdf = props.format === 'PDF'
  const filters = pdf ? props.summary.filters : props.filters
  const { blob, disposition } = pdf
    ? await apiFile('/summary/export.pdf', { method: 'POST', body: props.summary, timeoutMs: 30_000 }, 'application/pdf')
    : await apiFile('/dashboard/export.xlsx?' + selectionParams(filters), { method: 'GET', timeoutMs: 130_000 },
      'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

  const fallback = (pdf ? 'reo-summary-' : 'reo-analysis-') + filters.date_from + '_' + filters.date_to
  const extension = pdf ? '.pdf' : '.xlsx'
  const filename = disposition?.match(/filename="?([\w.-]+)"?/i)?.[1]
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = filename?.endsWith(extension) ? filename : fallback + extension
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
}

export function ExportButton(props: ExportProps) {
  const { mutate, isPending, error } = useMutation({ mutationFn: download, retry: false })
  const Icon = isPending ? LoaderCircle : Download
  return <div className="flex min-w-0 flex-col items-start gap-1">
    <button type="button" className={buttonClass()} disabled={isPending} onClick={() => mutate(props)}>
      <Icon aria-hidden className={isPending ? 'size-4 motion-safe:animate-spin' : 'size-4'} />
      {isPending ? 'Готовим ' : 'Скачать '}{props.format}
    </button>
    {error && <p role="alert" className="max-w-72 text-small text-neg-ink [overflow-wrap:anywhere]">
      Не удалось скачать {props.format}. {error.message} Попробуйте ещё раз.
    </p>}
  </div>
}
