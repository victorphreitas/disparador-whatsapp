# frontend/

Interface web do Disparador WhatsApp — React + TypeScript (Vite), TanStack Query, Tailwind + shadcn/ui.

## Rodar

```bash
cp .env.example .env   # opcional: sem ele valem os mesmos padrões
make fe-install        # na raiz do repositório
make fe-dev            # http://localhost:5173 (a API precisa estar em :8000)
```

## Scripts

| Comando             | O que faz                                                         |
| ------------------- | ----------------------------------------------------------------- |
| `npm run dev`       | Servidor de desenvolvimento em :5173                              |
| `npm run build`     | Checagem de tipos + build de produção                             |
| `npm test`          | Testes (vitest)                                                   |
| `npm run typecheck` | Só a checagem de tipos                                            |
| `npm run lint`      | oxlint                                                            |
| `npm run gen:api`   | Regenera `src/api/schema.d.ts` a partir da API em `$VITE_API_URL` |

`src/api/schema.d.ts` é gerado e versionado. Rode `npm run gen:api` sempre que a API mudar.

## Organização

- `src/api/`: cliente HTTP tipado pelo OpenAPI e hooks de dados.
- `src/auth/`: sessão, rota protegida e regras de papel.
- `src/app/`: providers, rotas e navegação.
- `src/layout/`, `src/pages/`, `src/components/`: telas; `components/ui/` vem do shadcn/ui.
- `src/lib/`: utilitários (`format.ts` concentra datas, moedas, percentuais e telefones em pt-BR).
