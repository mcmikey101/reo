import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useNavigate } from 'react-router'

import { clearAccountData, clearSession, currentAccount, sessionKey, type Account } from '../api/auth'
import { ApiError } from '../api/client'
import { paths } from '../paths'
import { buttonClass } from './button'
import { AppLayout } from './layout/AppLayout'

export function SessionGate() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const session = useQuery({
    queryKey: sessionKey,
    queryFn: async ({ signal }) => {
      const account = await currentAccount(signal)
      const previous = client.getQueryData<Account>(sessionKey)
      // Очистить данные до появления нового аккаунта в кеше сессии.
      if (previous && previous.id !== account.id) clearAccountData(client)
      return account
    },
    retry: false,
    refetchOnWindowFocus: 'always',
  })
  const unauthorized = session.error instanceof ApiError && session.error.status === 401

  useEffect(() => {
    function signOut() {
      clearSession(client, false)
      void navigate(paths.login, { replace: true })
    }
    if (unauthorized) {
      signOut()
      return
    }
    function onStorage(event: StorageEvent) {
      if (event.key === 'reo.session-change') window.location.reload()
    }
    window.addEventListener('storage', onStorage)
    window.addEventListener('reo:unauthorized', signOut)
    return () => {
      window.removeEventListener('storage', onStorage)
      window.removeEventListener('reo:unauthorized', signOut)
    }
  }, [client, navigate, unauthorized])

  if (unauthorized || session.isPending) return <output>Проверяем вход…</output>
  if (session.isError) return (
    <main className="p-6">
      <p role="alert" className="mb-3">Не удалось проверить вход. {session.error.message}</p>
      <button className={buttonClass()} onClick={() => void session.refetch()}>Повторить</button>
    </main>
  )
  return <AppLayout key={session.data.id} />
}
