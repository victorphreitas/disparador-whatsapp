#!/usr/bin/env bash
# Relatório de espaço para o volume cifrado da homologação (B3). SÓ LEITURA: não apaga, não limpa, não usa sudo.
# Uso: infra/homolog/space_report.sh   (antes e depois da limpeza: docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md §3)
set -euo pipefail

NEED_GIB=${PULSO_HOMOLOG_NEED_FREE_GIB:-60}
gib() { df -B1 --output=avail "$1" | tail -1 | awk '{printf "%.1f", $1 / 1073741824}'; }
size() { du -sh "$1" 2>/dev/null | cut -f1 || echo "-"; }

free=$(gib /)
printf '== Espaço (%s UTC)\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf '  livre em /                         %s GiB (exigido antes de criar o volume: %s GiB)\n' "$free" "$NEED_GIB"
awk -v f="$free" -v n="$NEED_GIB" 'BEGIN { exit !(f >= n) }' && echo "  OK      espaço suficiente para o volume de 32 GiB" ||
  echo "  FALTA   $(awk -v f="$free" -v n="$NEED_GIB" 'BEGIN { printf "%.1f", n - f }') GiB para criar o volume"

echo "== Cache de build do Docker, por último uso (compartilhado com outros projetos)"
docker buildx du --format json 2>/dev/null | python3 -c '
import json, re, sys
units = {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}
def parse(text):
    m = re.match(r"([\d.]+)\s*([A-Za-z]+)", text)
    return float(m[1]) * units[m[2]] if m else 0.0
# LastUsedAt vem humanizado (go-units): "N hours/days/weeks/months/years ago", com mês de 30 dias.
# O prune usa until=2160h = 90 dias; "3 months ago" ou mais já passa de 90 dias.
hours = {"second": 0, "minute": 0, "hour": 1, "day": 24, "week": 168, "month": 720, "year": 8760}
def age_hours(text):
    m = re.match(r"(\d+|an?|about an?|less than an?)\s+(second|minute|hour|day|week|month|year)", text.lower())
    if not m:
        return None
    n = int(m[1]) if m[1].isdigit() else 1
    return n * hours[m[2]]
buckets = {}
for line in sys.stdin:
    e = json.loads(line)
    h = age_hours(e["LastUsedAt"])
    key = "indefinido" if h is None else ("< 48 h" if h < 48 else ("48 h a 90 dias" if h < 2160 else ">= 90 dias"))
    b = buckets.setdefault(key, [0, 0.0, 0.0])
    b[0] += 1
    b[1] += parse(e["Size"])
    b[2] += 0 if e["Shared"] else parse(e["Size"])
for key in sorted(buckets):
    n, total, own = buckets[key]
    print(f"  {key:12} {n:4} registros  {total / 1e9:6.2f} GB  (não compartilhados {own / 1e9:6.2f} GB)")
' || echo "  (docker buildx du indisponível)"

echo "== Caches do usuário"
printf '  pip (http + wheels)                %s\n' "$(size ~/.cache/pip)"
printf '  npm                                %s\n' "$(size ~/.npm)"
printf '  Playwright (todas as revisões)     %s\n' "$(size ~/.cache/ms-playwright)"
printf '  Lixeira                            %s (%s itens)\n' "$(size ~/.local/share/Trash/files)" \
  "$(find ~/.local/share/Trash/files -mindepth 1 -maxdepth 1 2>/dev/null | wc -l)"
echo "== Fora do plano (não tocar): Hugging Face $(size ~/.cache/huggingface), Steam $(size ~/.local/share/Steam), imagens, volumes e contêineres do Docker"
