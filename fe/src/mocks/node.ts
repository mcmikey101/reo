// Моки в тестах (Vitest): подключаются в src/test/setup.ts
import { setupServer } from 'msw/node'

import { handlers } from './handlers'
import { pointHandlers } from './points'
import { sourceHandlers } from './sources'

export const server = setupServer(...handlers, ...pointHandlers(), ...sourceHandlers())
