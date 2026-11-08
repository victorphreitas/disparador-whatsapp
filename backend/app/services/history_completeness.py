"""Completude do PROVEDOR (M8.4, PLANO_M8 §3.7 B). Puro: o mesmo cálculo serve ao arquivo (verificação, sem
banco), aos chunks gravados (relatório) e ao encerramento da importação.

O fim do script NÃO é completude: o Pulso só declara o que o provedor entregou, a partir de `phase`,
`chunk_order`, `progress` e `errors[]` de cada chunk. Precedência do estado:

1. `declined`     — algum chunk com 2593109 (a empresa recusou o compartilhamento);
2. `unavailable`  — só erros do provedor: nenhum chunk com mensagem e nenhum progresso informado;
3. `complete`     — `progress = 100` visto e nenhum erro do provedor;
4. `incomplete`   — algum progresso informado sem 100, ou 100 acompanhado de erro do provedor;
5. `unknown`      — nenhum progresso informado (inclusive arquivo sem chunks): progresso desconhecido.

Fase ausente NÃO é perda: a Meta não manda chunk de fase sem mensagens (F4). Por isso fase ausente é só
informação, e as lacunas de `chunk_order` são ALERTAS de hipótese (a semântica da sequência não foi confirmada
pela Meta), que nunca mudam o estado.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.models.enums import HistoryProviderStatus

# Fases documentadas pela Meta para o histórico de 6 meses (0: até 1 dia; 1: até 90; 2: até 180).
KNOWN_PHASES = (0, 1, 2)


@dataclass(frozen=True)
class ChunkFacts:
    sha256: str
    phase: int | None
    chunk_order: int | None
    progress: int | None
    declined: bool
    provider_errors: int
    item_count: int


@dataclass(frozen=True)
class PhaseFacts:
    chunks: int
    chunk_orders: list[int]
    without_order: int
    gaps_suspected: list[int]  # ordens ausentes entre a menor e a maior recebidas (hipótese)
    order_conflicts: list[int]  # mesma ordem com conteúdos diferentes

    def as_report(self) -> dict[str, Any]:
        return {
            "chunks": self.chunks,
            "chunk_orders": self.chunk_orders,
            "without_order": self.without_order,
            "gaps_suspected": self.gaps_suspected,
            "order_conflicts": self.order_conflicts,
        }


@dataclass(frozen=True)
class ProviderAssessment:
    state: HistoryProviderStatus
    final: bool  # a importação está encerrada; sem isto o estado é provisório
    chunks: int
    chunks_with_messages: int
    progress_max: int | None
    progress_100_seen: bool
    declined_chunks: int
    provider_errors: int
    phases: dict[int, PhaseFacts]
    chunks_without_phase: int
    phases_without_chunks: list[int]
    alerts: list[str] = field(default_factory=list)

    def as_report(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "final": self.final,
            "chunks": self.chunks,
            "chunks_with_messages": self.chunks_with_messages,
            "progress_max": self.progress_max,
            "progress_100_seen": self.progress_100_seen,
            "declined_chunks": self.declined_chunks,
            "provider_errors": self.provider_errors,
            "phases": {str(phase): facts.as_report() for phase, facts in sorted(self.phases.items())},
            "chunks_without_phase": self.chunks_without_phase,
            # Informação, não falha: fase sem mensagens não gera chunk.
            "phases_without_chunks": self.phases_without_chunks,
            "alerts": self.alerts,
        }


def _phase(chunks: list[ChunkFacts]) -> PhaseFacts:
    by_order: dict[int, set[str]] = {}
    without = 0
    for chunk in chunks:
        if chunk.chunk_order is None:
            without += 1
        else:
            by_order.setdefault(chunk.chunk_order, set()).add(chunk.sha256)
    orders = sorted(by_order)
    gaps = sorted(set(range(orders[0], orders[-1] + 1)) - set(orders)) if orders else []
    conflicts = [order for order in orders if len(by_order[order]) > 1]
    return PhaseFacts(len(chunks), orders, without, gaps, conflicts)


def _progress_regressed(chunks: list[ChunkFacts]) -> bool:
    """Ao longo de (phase, chunk_order) o progresso não deveria cair (hipótese, só alerta)."""
    ordered = sorted(
        (c for c in chunks if c.phase is not None and c.chunk_order is not None and c.progress is not None),
        key=lambda c: (c.phase or 0, c.chunk_order or 0),
    )
    highest = -1
    for chunk in ordered:
        assert chunk.progress is not None
        if chunk.progress < highest:
            return True
        highest = max(highest, chunk.progress)
    return False


def assess_provider(facts: Iterable[ChunkFacts], *, final: bool) -> ProviderAssessment:
    # O mesmo chunk (mesmo SHA) conta uma vez, como no registro da importação.
    distinct: dict[str, ChunkFacts] = {}
    for chunk in facts:
        distinct.setdefault(chunk.sha256, chunk)
    chunks = list(distinct.values())
    progresses = [c.progress for c in chunks if c.progress is not None]
    progress_max = max(progresses) if progresses else None
    declined = sum(c.declined for c in chunks)
    # Os itens do 2593109 já estão em `declined`; aqui ficam os OUTROS erros do provedor.
    errors = sum(max(0, c.provider_errors - int(c.declined)) for c in chunks)
    with_messages = sum(c.item_count > 0 for c in chunks)
    by_phase: dict[int, list[ChunkFacts]] = {}
    for chunk in chunks:
        if chunk.phase is not None:
            by_phase.setdefault(chunk.phase, []).append(chunk)
    phases = {phase: _phase(items) for phase, items in by_phase.items()}
    # Chunk só de erros não traz metadata: não conta como chunk sem fase.
    without_phase = sum(c.phase is None and not c.provider_errors for c in chunks)

    if declined:
        state = HistoryProviderStatus.DECLINED
    elif errors and not with_messages and progress_max is None:
        state = HistoryProviderStatus.UNAVAILABLE
    elif progress_max == 100 and not errors:
        state = HistoryProviderStatus.COMPLETE
    elif progress_max is not None:
        state = HistoryProviderStatus.INCOMPLETE
    else:
        state = HistoryProviderStatus.UNKNOWN

    alerts: list[str] = []
    if not chunks:
        alerts.append("no_provider_evidence")
    if errors:
        alerts.append("provider_errors")
    if progress_max == 100 and errors:
        alerts.append("progress_100_with_provider_errors")
    if any(p.gaps_suspected for p in phases.values()):
        alerts.append("chunk_order_gap_suspected")
    if any(p.order_conflicts for p in phases.values()):
        alerts.append("chunk_order_conflict")
    if _progress_regressed(chunks):
        alerts.append("progress_regression_suspected")
    if without_phase and chunks:
        alerts.append("chunks_without_phase")
    if any(phase not in KNOWN_PHASES for phase in phases):
        alerts.append("unknown_phase")
    return ProviderAssessment(
        state=state,
        final=final,
        chunks=len(chunks),
        chunks_with_messages=with_messages,
        progress_max=progress_max,
        progress_100_seen=progress_max == 100,
        declined_chunks=declined,
        provider_errors=errors,
        phases=phases,
        chunks_without_phase=without_phase,
        phases_without_chunks=[phase for phase in KNOWN_PHASES if phase not in phases],
        alerts=alerts,
    )
