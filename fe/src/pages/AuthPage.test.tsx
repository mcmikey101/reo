import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'

import { authHandlers } from '../mocks/auth'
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
