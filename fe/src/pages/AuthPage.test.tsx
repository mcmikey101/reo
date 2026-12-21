import { focusManager } from '@tanstack/react-query'
import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { expect, it } from 'vitest'

import { API_URL } from '../api/client'
import { authHandlers } from '../mocks/auth'
import { demoImportPoint } from '../mocks/csvImport'
import { server } from '../mocks/node'
import { renderApp } from '../test/render'

it('требует вход, регистрирует, открывает дашборд и завершает сессию', async () => {
  server.use(...authHandlers())
  const user = userEvent.setup()
  const { router } = renderApp('/points')
  await user.click(await screen.findByRole('link', { name: 'Зарегистрироваться' }))
  await user.type(await screen.findByLabelText('Имя'), 'Анна')
  await user.type(screen.getByLabelText('Название организации'), 'Кафе')
  await user.type(screen.getByLabelText('Email'), 'anna@example.org')
  await user.type(screen.getByLabelText('Пароль'), 'test1234')
  await user.click(screen.getByRole('button', { name: 'Зарегистрироваться' }))
  await screen.findByRole('heading', { name: 'Вход' })
  expect(await screen.findByDisplayValue('anna@example.org')).toBeInTheDocument()
  await user.type(screen.getByLabelText('Пароль'), 'test1234')
  await user.click(screen.getByRole('button', { name: 'Войти' }))
  expect(await screen.findByRole('heading', { name: 'Дашборд' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Выйти' }))
  expect(await screen.findByRole('heading', { name: 'Вход' })).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/login')
})

it('загружает точки нового аккаунта после повторной проверки сессии', async () => {
  const firstPoint = { ...demoImportPoint, name: 'Первая точка' }
  const nextPoint = { ...demoImportPoint, id: 'next-point', name: 'Вторая точка' }
  let accountId = 'first'
  let point = firstPoint
  server.use(
    http.get(`${API_URL}/auth/me`, () => HttpResponse.json({ id: accountId, name: 'Тест', email: `${accountId}@example.org` })),
    http.get(`${API_URL}/points`, () => HttpResponse.json({ items: [point], total: 1, limit: 50, offset: 0 })),
  )

  focusManager.setFocused(false)
  try {
    renderApp('/points')
    expect(await screen.findByRole('button', { name: firstPoint.name })).toBeVisible()

    accountId = 'second'
    point = nextPoint
    act(() => focusManager.setFocused(true))

    expect(await screen.findByRole('button', { name: nextPoint.name })).toBeVisible()
    expect(screen.queryByRole('button', { name: firstPoint.name })).not.toBeInTheDocument()
  } finally {
    focusManager.setFocused(undefined)
  }
})
