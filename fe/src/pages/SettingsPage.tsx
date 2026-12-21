import { Building2, Check, UserRound } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useBlocker } from 'react-router'

import { ApiError } from '../api/client'
import { useSettings, useUpdateSettings, type Settings, type SettingsUpdate } from '../api/settings'
import { buttonClass } from '../components/button'
import { PageHeader } from '../components/PageHeader'
import { paths } from '../paths'

const sections = {
  profile: { label: 'Профиль', icon: UserRound },
  organization: { label: 'Организация', icon: Building2 },
}
type Section = keyof typeof sections
const discard = 'Выйти без сохранения изменений?'
const inputClass = 'mt-1.5 h-10 w-full min-w-0 rounded-ctl border border-input-line bg-surface px-3 read-only:bg-surface-2 read-only:text-ink-3 aria-invalid:border-neg'

export function SettingsPage() {
  const query = useSettings()
  return (
    <>
      <PageHeader title="Настройки" description="Профиль и организация" />
      {query.isPending ? <output>Загружаем настройки…</output> : query.data ?
        <SettingsForm settings={query.data} /> :
        <div role="alert">
          <p className="mb-3">Не удалось загрузить настройки. {query.error.message}</p>
          <button className={buttonClass()} onClick={() => void query.refetch()}>Повторить</button>
        </div>}
    </>
  )
}

function SettingsForm({ settings }: { settings: Settings }) {
  const [section, setSection] = useState<Section>('profile')
  const [draft, setDraft] = useState<{ name?: string; industry?: string }>({})
  const save = useUpdateSettings()
  const profile = section === 'profile'
  const originalName = settings[section].name
  const originalIndustry = settings.organization.industry ?? ''
  const name = draft.name ?? originalName
  const industry = draft.industry ?? originalIndustry
  const dirty = name !== originalName || industry !== originalIndustry
  const blank = !name.trim()

  useBlocker(({ nextLocation }) =>
    dirty && nextLocation.pathname !== paths.login && (save.isPending || !window.confirm(discard)))

  useEffect(() => {
    if (!dirty) return
    function beforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    function beforeLogout(event: Event) {
      if (save.isPending || !window.confirm(discard)) event.preventDefault()
    }
    window.addEventListener('beforeunload', beforeUnload)
    window.addEventListener('reo:before-logout', beforeLogout)
    return () => {
      window.removeEventListener('beforeunload', beforeUnload)
      window.removeEventListener('reo:before-logout', beforeLogout)
    }
  }, [dirty, save.isPending])

  function selectSection(next: Section) {
    if (section === next || (dirty && !window.confirm(discard))) return
    setSection(next)
    setDraft({})
    save.reset()
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!dirty || blank || save.isPending) return
    const changes: SettingsUpdate = {}
    if (profile) {
      changes.profile = { name: name.trim() }
    } else {
      changes.organization = {}
      if (name !== originalName) changes.organization.name = name.trim()
      if (industry !== originalIndustry) changes.organization.industry = industry.trim() || null
    }
    save.mutate(changes, { onSuccess: () => setDraft({}) })
  }

  const details = save.error instanceof ApiError
    ? save.error.details as { fields?: { field: string; message: string }[] } | null : null
  const nameError = blank ? 'Заполните поле' : details?.fields?.find(item => item.field === section + '.name')?.message
  const industryError = details?.fields?.find(item => item.field === 'organization.industry')?.message

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[200px_minmax(0,640px)]">
      <nav aria-label="Разделы настроек" className="grid gap-1 rounded-sheet border border-line bg-surface p-2">
        {(Object.keys(sections) as Section[]).map(key => {
          const { label, icon: Icon } = sections[key]
          return (
            <button key={key} type="button" aria-pressed={section === key} disabled={save.isPending}
              className="flex h-10 items-center gap-2 rounded-ctl px-3 text-ink-2 hover:bg-hover aria-pressed:bg-nav-active aria-pressed:font-semibold aria-pressed:text-ink"
              onClick={() => selectSection(key)}>
              <Icon aria-hidden className="size-4" /> {label}
            </button>
          )
        })}
      </nav>
      <form className="grid w-full min-w-0 max-w-[640px] gap-5 rounded-sheet border border-line bg-surface p-4 sm:p-6" onSubmit={submit}>
        <h2 className="text-panel">{sections[section].label}</h2>
        <div className="min-w-0">
          <label htmlFor="settings-name" className="font-medium">{profile ? 'Имя' : 'Название организации'}</label>
          <input id="settings-name" className={inputClass} value={name} required maxLength={120}
            autoComplete={profile ? 'name' : 'organization'} disabled={save.isPending}
            aria-invalid={!!nameError} aria-describedby={nameError ? 'name-error' : undefined}
            onChange={event => {
              save.reset()
              setDraft({ ...draft, name: event.target.value })
            }} />
          {nameError && <p id="name-error" className="mt-1 text-small text-neg-ink">{nameError}</p>}
        </div>
        {profile ? (
          <label className="min-w-0">Email
            <input className={inputClass} type="email" value={settings.profile.email} readOnly />
          </label>
        ) : (
          <div className="min-w-0">
            <label htmlFor="industry" className="font-medium">Отрасль <span className="font-normal text-ink-3">(необязательно)</span></label>
            <input id="industry" className={inputClass} value={industry} maxLength={120} disabled={save.isPending}
              aria-invalid={!!industryError} aria-describedby={industryError ? 'industry-error' : undefined}
              onChange={event => {
                save.reset()
                setDraft({ ...draft, industry: event.target.value })
              }} />
            {industryError && <p id="industry-error" className="mt-1 text-small text-neg-ink">{industryError}</p>}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <button className={buttonClass({ kind: 'primary' })} disabled={!dirty || blank || save.isPending}>
            {save.isPending ? 'Сохраняем…' : 'Сохранить'}
          </button>
          {save.isSuccess && <output className="flex items-center gap-1 text-pos-ink"><Check aria-hidden className="size-4" />Сохранено</output>}
          {save.isError && <p role="alert" className="text-neg-ink">{save.error.message}</p>}
        </div>
      </form>
    </div>
  )
}
