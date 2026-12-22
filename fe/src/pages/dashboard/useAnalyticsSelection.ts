import { useEffect } from 'react'
import { useSearchParams } from 'react-router'

import { readSelection, selectionParams, useDashboardSources, type Selection } from '../../api/dashboard'

export function useAnalyticsSelection({ allowReviewPanel = false } = {}) {
  const [search, setSearch] = useSearchParams()
  const urlSelection = readSelection(search)
  const valid = !!urlSelection.date_from && urlSelection.date_from <= urlSelection.date_to
  const showReviews = allowReviewPanel && search.get('view') === 'reviews' && valid
  const sources = useDashboardSources(!showReviews)
  const { point_ids: pointIds, source_ids: sourceIds } = urlSelection
  const checkSources = !showReviews && pointIds.length > 0 && sourceIds.length > 0
  const availableSources = sources.data
  const selectedSourceIds = checkSources && availableSources
    ? sourceIds.filter(id => availableSources.some(source => source.id === id && pointIds.includes(source.point_id)))
    : sourceIds
  const selection = { ...urlSelection, source_ids: selectedSourceIds }
  const params = selectionParams(selection).toString()
  const removedSources = selectedSourceIds.length !== sourceIds.length

  useEffect(() => {
    if (removedSources) setSearch(params, { replace: true })
  }, [params, removedSources, setSearch])

  return {
    selection, search, params, sources, valid, showReviews, waitingForSources: checkSources && sources.isPending,
    change: (next: Selection) => setSearch(selectionParams(next), { replace: true }),
    reset: () => setSearch({}, { replace: true }),
  }
}
