import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterEach, expect, it, vi } from 'vitest'

import { API_URL } from '../api/client'
import { server } from '../mocks/node'
import { renderApp } from '../test/render'

const url = API_URL + '/settings'
const profile = { name: 'Тест', email: 'test@example.org' }
const organization = { name: 'Кафе', industry: null }

afterEach(() => vi.restoreAllMocks())

it('сохраняет только имя и показывает результат после перехода между разделами', async () => {
  const user = userEvent.setup()
  let patch: unknown
  server.use(http.patch(url, async ({ request }) => {
    patch = await request.json()
    return HttpResponse.json({ profile: { ...profile, name: 'Анна' }, organization })
  }))
  renderApp('/settings')
  const name = await screen.findByLabelText('Имя')
  expect(screen.getByLabelText('Email')).toHaveAttribute('readonly')
  const save = screen.getByRole('button', { name: 'Сохранить' })
  expect(save).toBeDisabled()
  await user.clear(name)
  await user.type(name, '   ')
  expect(save).toBeDisabled()
  expect(screen.getByText('Заполните поле')).toBeVisible()
  await user.type(name, 'Анна ')
  await user.click(save)
  expect(await screen.findByText('Сохранено')).toBeVisible()
  expect(patch).toEqual({ profile: { name: 'Анна' } })
  expect(save).toBeDisabled()
  await user.click(screen.getByRole('button', { name: 'Организация' }))
  await user.click(screen.getByRole('button', { name: 'Профиль' }))
  expect(screen.getByLabelText('Имя')).toHaveValue('Анна')
})

it('сохраняет название и позволяет очистить отрасль', async () => {
  const user = userEvent.setup()
  const patches: unknown[] = []
  server.use(http.patch(url, async ({ request }) => {
    patches.push(await request.json())
    return HttpResponse.json({ profile, organization: {
      name: 'Кафе 2', industry: patches.length === 1 ? 'Еда' : null,
    } })
  }))
  renderApp('/settings')
  await user.click(await screen.findByRole('button', { name: 'Организация' }))
  await user.type(screen.getByLabelText('Название организации'), ' 2')
  await user.type(screen.getByLabelText(/Отрасль/), 'Еда')
  await user.click(screen.getByRole('button', { name: 'Сохранить' }))
  await screen.findByText('Сохранено')
  await user.clear(screen.getByLabelText(/Отрасль/))
  await user.click(screen.getByRole('button', { name: 'Сохранить' }))
  await screen.findByText('Сохранено')
  expect(patches).toEqual([{ organization: { name: 'Кафе 2', industry: 'Еда' } }, { organization: { industry: null } }])
})

it('сохраняет черновик при ошибке и запрашивает подтверждение перед уходом', async () => {
  const user = userEvent.setup()
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  server.use(http.patch(url, () => HttpResponse.error()))
  renderApp('/settings')
  await user.type(await screen.findByLabelText('Имя'), ' 2')
  await user.click(screen.getByRole('button', { name: 'Сохранить' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('API недоступен')
  await user.click(screen.getByRole('button', { name: 'Организация' }))
  await user.click(screen.getByRole('link', { name: 'Дашборд' }))
  await user.click(screen.getByRole('button', { name: 'Выйти' }))
  expect(confirm).toHaveBeenCalledTimes(3)
  expect(screen.getByLabelText('Имя')).toHaveValue('Тест 2')
  confirm.mockReturnValue(true)
  await user.click(screen.getByRole('link', { name: 'Дашборд' }))
  expect(await screen.findByRole('heading', { name: 'Дашборд' })).toBeVisible()
})

it('повторяет загрузку после ошибки', async () => {
  server.use(http.get(url, () => HttpResponse.error(), { once: true }))
  renderApp('/settings')
  await userEvent.click(await screen.findByRole('button', { name: 'Повторить' }))
  expect(await screen.findByLabelText('Имя')).toHaveValue('Тест')
})
