import { LogOut } from 'lucide-react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router'

import { clearSession } from '../../api/auth'
import { apiRequest } from '../../api/client'
import { buttonClass } from '../button'
import { paths } from '../../paths'
import { HealthIndicator } from '../HealthIndicator'
import { BrandMark } from './BrandMark'

/** Шапка 56 px: логотип над меню, индикатор состояния и профиль справа */
export function Header() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const logout = useMutation({
    mutationFn: () => apiRequest('/auth/logout', { method: 'POST' }),
    onSuccess() {
      clearSession(client)
      void navigate(paths.login, { replace: true })
    },
  })
  return (
    <header className="sticky top-0 z-20 flex h-14 items-center gap-1 border-b sm:gap-3 border-line bg-surface">
      <div className="flex h-full shrink-0 items-center px-3 sm:w-58 sm:pr-4 sm:pl-5">
        <Link to={paths.dashboard} className="flex items-center gap-2.5 rounded-ctl text-ink">
          <BrandMark className="size-6.5" />
          <span className="text-brand max-[360px]:sr-only">reo</span>
        </Link>
      </div>

      <div className="flex-1" />

      <HealthIndicator />

      {logout.isError && <p role="alert" className="absolute top-full right-4 rounded-ctl bg-surface p-3 text-neg-ink shadow-pop">
        Не удалось выйти. Повторите попытку.
      </p>}
      <button title="Выйти" className={buttonClass({ kind: 'ghost' })} disabled={logout.isPending} onClick={() => {
        if (window.dispatchEvent(new Event('reo:before-logout', { cancelable: true }))) logout.mutate()
      }}>
        <LogOut aria-hidden className="size-4" /> <span className="max-sm:sr-only">Выйти</span>
      </button>
    </header>
  )
}
