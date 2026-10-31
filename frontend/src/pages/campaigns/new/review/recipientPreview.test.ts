import { parsePreview, randomIndices } from './recipientPreview'

describe('randomIndices', () => {
  it('não repete e fica dentro do intervalo', () => {
    for (let round = 0; round < 50; round += 1) {
      const indices = randomIndices(8, 5)

      expect(new Set(indices).size).toBe(5)
      expect(indices.every((index) => index >= 0 && index < 8)).toBe(true)
    }
  })

  it('com menos de 5 válidos, devolve todos', () => {
    expect(randomIndices(3, 5)).toEqual([0, 1, 2])
  })

  it('sem válidos, não devolve nada', () => {
    expect(randomIndices(0, 5)).toEqual([])
  })

  it('é determinístico com o sorteio fixo', () => {
    expect(randomIndices(6, 2, () => 0)).toEqual([0, 1])
    expect(randomIndices(6, 1, () => 0.99)).toEqual([5])
  })
})

describe('parsePreview', () => {
  it('aceita o formato da API', () => {
    const preview = { header: { type: 'IMAGE', value: null }, body: 'Oi', footer: null, buttons: ['Quero'] }

    expect(parsePreview(preview)).toEqual(preview)
  })

  it.each([
    [{}],
    [{ body: 1 }],
    [{ body: 'Oi', buttons: [1] }],
    [{ body: 'Oi', buttons: 'Quero' }],
    [{ body: 'Oi', header: { value: 'x' } }],
    [{ body: 'Oi', footer: 3 }],
  ])('recusa %j', (preview) => {
    expect(parsePreview(preview)).toBeNull()
  })
})
