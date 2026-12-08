import { useQueryClient } from '@tanstack/react-query'
import { Plug, Upload } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { buttonClass } from '../components/button'
import { EmptyState } from '../components/EmptyState'
import { PageHeader } from '../components/PageHeader'
import { saveLastImportReport, useLastImportReport } from '../state/lastImportReport'
import { CsvImportDialog } from './sources/CsvImportDialog'
import { CsvImportReport } from './sources/CsvImportReport'
import { PlatformSources } from './sources/PlatformSources'
import { sourcesKey } from '../api/sources'

/** M2. Источники — docs/screens.md */
export function SourcesPage() {
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const linkedPointId = searchParams.get('point_id') || undefined
  const platformPointId = searchParams.get('source') === 'yandex_maps' ? linkedPointId : undefined
  const csvPointId = platformPointId ? undefined : linkedPointId
  const [importOpen, setImportOpen] = useState(false)
  const { data: report } = useLastImportReport()
  const [restored, setRestored] = useState(() => Boolean(report))

  function closeImport() {
    setImportOpen(false)
    if (csvPointId) {
      const nextSearchParams = new URLSearchParams(searchParams)
      nextSearchParams.delete('point_id')
      setSearchParams(nextSearchParams, { replace: true })
    }
  }

  return (
    <>
      <PageHeader
        title="Источники"
        description="Загрузка отзывов по точкам"
        actions={
          <button type="button" className={buttonClass({ kind: 'primary' })} onClick={() => setImportOpen(true)}>
            <Upload aria-hidden className="size-4" strokeWidth={1.75} />
            Импорт CSV
          </button>
        }
      />
      {report && <CsvImportReport key={report.result.import_id} report={report} restored={restored} />}
      <PlatformSources key={platformPointId} initialPointId={platformPointId} />
      {!report && <EmptyState icon={Plug} title="Импорт отзывов" text="Загрузите отзывы из CSV для одной из ваших точек." />}
      {(importOpen || csvPointId) && (
        <CsvImportDialog
          key={csvPointId}
          initialPointId={csvPointId}
          onClose={closeImport}
          onImported={(nextReport) => {
            saveLastImportReport(queryClient, nextReport)
            void queryClient.invalidateQueries({ queryKey: [...sourcesKey, nextReport.result.point_id] })
            setRestored(false)
            closeImport()
          }}
        />
      )}
    </>
  )
}
