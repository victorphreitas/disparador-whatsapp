import '@testing-library/jest-dom/vitest'

import { cleanup } from '@testing-library/react'

// O Select do Radix usa APIs que o jsdom não implementa.
Element.prototype.hasPointerCapture = () => false
Element.prototype.setPointerCapture = () => {}
Element.prototype.releasePointerCapture = () => {}
Element.prototype.scrollIntoView = () => {}

afterEach(() => {
  cleanup()
  localStorage.clear()
  vi.unstubAllGlobals()
})
