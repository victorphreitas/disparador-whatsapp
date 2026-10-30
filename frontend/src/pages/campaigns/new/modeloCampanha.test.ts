/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

it('o modelo baixado é idêntico ao CSV de exemplo do projeto', () => {
  const read = (path: string) => readFileSync(resolve(process.cwd(), path))

  expect(read('public/modelo_campanha.csv').equals(read('../docs/exemplos/campanha_exemplo.csv'))).toBe(
    true,
  )
})
