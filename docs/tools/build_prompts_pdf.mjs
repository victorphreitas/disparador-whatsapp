// Gera docs/PROMPTS_CLAUDE_CODE_v1.2.pdf a partir do Markdown. Uso, na raiz: node docs/tools/build_prompts_pdf.mjs
// Não adiciona dependência ao projeto: usa `npx marked` e o Playwright já instalado em frontend/.
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const root = resolve(here, '../..')
const source = resolve(root, 'docs/PROMPTS_CLAUDE_CODE_v1.2.md')
const target = resolve(root, 'docs/PROMPTS_CLAUDE_CODE_v1.2.pdf')
const { chromium } = createRequire(resolve(root, 'frontend/package.json'))('playwright')

const slug = (html) =>
  html
    .replace(/<[^>]+>/g, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s-]/gu, '')
    .trim()
    .replace(/\s/g, '-')

// Saída para arquivo: por pipe o processo do marked termina antes de escrever tudo e o HTML sai cortado.
const workDir = mkdtempSync(join(tmpdir(), 'prompts-pdf-'))
const htmlPath = join(workDir, 'body.html')
execFileSync('npx', ['--yes', 'marked@18', '--gfm', '-i', source, '-o', htmlPath], { stdio: 'inherit' })
const body = readFileSync(htmlPath, 'utf8').replace(
  /<h([1-3])>(.*?)<\/h\1>/g,
  (_, level, text) => `<h${level} id="${slug(text)}">${text}</h${level}>`,
)
rmSync(workDir, { recursive: true })

// Tabelas da v1.1 são texto alinhado por colunas: reduz a fonte para não quebrar a linha e desalinhar.
const BLOCK_WIDTH_PT = 498
const CHAR_WIDTH_EM = 0.602
const fitLayoutTable = (html) =>
  html.replace(/<pre><code class="language-text">([\s\S]*?)<\/code><\/pre>/g, (block, code) => {
    const lines = code.replace(/&[a-z#0-9]+;/g, '_').split('\n')
    const longest = Math.max(...lines.map((line) => line.length))
    if (longest <= 105 || longest > 150 || !lines.some((line) => /\S {4,}\S/.test(line))) return block
    const size = (BLOCK_WIDTH_PT / (longest * CHAR_WIDTH_EM)).toFixed(2)
    return block.replace('<pre>', `<pre style="font-size:${size}pt;white-space:pre">`)
  })

const css = readFileSync(resolve(here, 'prompts.css'), 'utf8')
const html = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<title>Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.2</title><style>${css}</style></head>
<body>${fitLayoutTable(body)}</body></html>`

const footer = `<div style="width:100%;font:7px 'Liberation Sans',sans-serif;color:#555;padding:0 14mm;display:flex;justify-content:space-between">
<span>Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.2</span>
<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>`

const browser = await chromium.launch()
const page = await browser.newPage()
await page.setContent(html, { waitUntil: 'load' })
await page.pdf({
  path: target,
  preferCSSPageSize: true,
  printBackground: true,
  outline: true,
  tagged: true,
  displayHeaderFooter: true,
  headerTemplate: '<span></span>',
  footerTemplate: footer,
})
await browser.close()
console.log(target)
