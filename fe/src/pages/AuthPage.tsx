import { useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'

import { clearSession, sessionKey, submitAccount } from '../api/auth'
import { ApiError } from '../api/client'
import { buttonClass } from '../components/button'
import { BrandMark } from '../components/layout/BrandMark'
import { paths } from '../paths'

const labels = { name: 'Имя', organization_name: 'Название организации', email: 'Email', password: 'Пароль' }
type Field = keyof typeof labels
const registerFields: Field[] = ['name', 'organization_name', 'email', 'password']
const loginFields: Field[] = ['email', 'password']
const passwordHint = 'От 8 символов, включая букву и цифру'

export function AuthPage({ register = false }: { register?: boolean }) {
  const navigate = useNavigate()
  const location = useLocation()
  const client = useQueryClient()
  const [visible, setVisible] = useState(false)
  const [pending, setPending] = useState(false)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const title = register ? 'Регистрация' : 'Вход'
  const fields = register ? registerFields : loginFields

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const form = new FormData(event.currentTarget)
    const body: Record<string, string> = {}
    const issues: Record<string, string> = {}
    for (const field of fields) {
      const value = String(form.get(field) ?? '')
      body[field] = field === 'password' ? value : value.trim()
      if (!body[field]) issues[field] = 'Заполните поле'
    }
    const password = body.password
    if (register && ([...password].length < 8 || !/\p{L}/u.test(password) || !/\p{Nd}/u.test(password))) {
      issues.password = passwordHint
    }
    setErrors(issues)
    if (Object.keys(issues).length) return
    setPending(true)
    try {
      const account = await submitAccount(register, body)
      if (register) {
        await navigate(paths.login, { replace: true, state: { email: account.email } })
      } else {
        clearSession(client)
        client.setQueryData(sessionKey, account)
        await navigate(paths.dashboard, { replace: true })
      }
    } catch (error) {
      if (error instanceof ApiError) {
        const details = error.details as { fields?: { field: string; message: string }[] } | null
        if (error.code === 'email_already_exists') issues.email = error.message
        else if (details?.fields?.length) {
          for (const { field, message } of details.fields) {
            issues[field] = field === 'email' ? 'Проверьте адрес электронной почты' : message
          }
        } else issues.form = error.message
      } else issues.form = 'Не удалось отправить форму. Повторите попытку.'
      setErrors({ ...issues })
    } finally {
      setPending(false)
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center px-4 py-8">
      <title>{title} · reo</title>
      <section className="w-full max-w-[420px] rounded-sheet border border-line bg-surface p-6 sm:p-8">
        <div className="mb-7 flex items-center gap-2 text-brand"><BrandMark className="size-7" />reo</div>
        <h1 className="mb-5 text-h1">{title}</h1>
        {!register && location.state?.email && <output className="mb-4 block text-pos-ink">Аккаунт создан. Введите пароль для входа.</output>}
        <form className="grid gap-4" onSubmit={submit}>
          {fields.map(field => {
            const secret = field === 'password'
            const email = field === 'email'
            const help = errors[field] || (secret && register && passwordHint)
            return <div key={field}>
              <label className="mb-1.5 block font-medium" htmlFor={field}>{labels[field]}</label>
              <div className="relative">
                <input required id={field} name={field} disabled={pending}
                  type={secret && !visible ? 'password' : email ? 'email' : 'text'}
                  autoComplete={secret ? (register ? 'new-password' : 'current-password') : field === 'organization_name' ? 'organization' : field}
                  defaultValue={email && !register ? location.state?.email : undefined}
                  maxLength={secret ? 256 : email ? 254 : 120}
                  aria-invalid={!!errors[field]} aria-describedby={help ? field + '-help' : undefined}
                  className="h-10 w-full rounded-ctl border border-input-line px-3 aria-invalid:border-neg pr-11" />
                {secret && <button type="button" className="absolute inset-y-0 right-0 grid w-10 place-items-center text-ink-2"
                  aria-label={visible ? 'Скрыть пароль' : 'Показать пароль'} onClick={() => setVisible(!visible)}>
                  {visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>}
              </div>
              {help && <p id={field + '-help'} className={errors[field] ? 'mt-1 text-small text-neg-ink' : 'mt-1 text-small text-ink-3'}>{help}</p>}
            </div>
          })}
          {errors.form && <p role="alert" className="text-neg-ink">{errors.form}</p>}
          <button type="submit" className={buttonClass({ kind: 'primary' })} disabled={pending}>
            {pending ? 'Отправляем…' : register ? 'Зарегистрироваться' : 'Войти'}
          </button>
        </form>
        <p className="mt-5 text-center text-ink-2">
          {register ? 'Уже есть аккаунт? ' : 'Впервые в reo? '}
          <Link className="font-medium text-ink underline underline-offset-4" to={register ? paths.login : paths.register}>
            {register ? 'Войти' : 'Зарегистрироваться'}
          </Link>
        </p>
      </section>
    </main>
  )
}
