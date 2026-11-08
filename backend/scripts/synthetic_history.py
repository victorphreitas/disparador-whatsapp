"""Gerador DETERMINÍSTICO de arquivo canônico sintético (`pulso.history.canonical/1`) para testes e ensaio.

Uso, dentro de backend/:
    python -m scripts.synthetic_history --out /caminho/arquivo.json [--threads 200] [--messages 25] [--seed 7]

Tudo fictício: números na faixa 552199xxxxxxx, wamids `wamid.SYNTH.*`, textos fixos. O canal declarado é o do
provedor mock (ou o informado). O arquivo mistura de propósito: 3 fases, chunks embaralhados, mensagens do
contato e do negócio, direção desconhecida (sem `from`), pedidos de saída, a mesma mensagem em dois chunks, um
item malformado, um chunk vazio e status `history_context` variados. Opções do M8.7 (ensaio de volume):
`--media-rate`, `--bad-timestamps` (ilegíveis e no futuro), `--duplicate-chunks`, `--repeats`.
"""

import argparse
import json
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID
from app.services.history_canonical import CANONICAL_FILE_FORMAT

BASE_TS = 1_754_000_000  # 31/07/2025, bem no passado
FUTURE_TS = 2_100_000_000  # 18/07/2036: horário "no futuro", ainda aceito pelo parser
STATUSES = ("read", "delivered", "sent", "played", "error", "pending")
TEXTS = ("Oi, tudo bem?", "Tem no tamanho M?", "Obrigado!", "Qual o prazo?", "Pode separar?")


@dataclass(frozen=True)
class Spec:
    threads: int = 50
    messages: int = 10  # por conversa
    chunk_size: int = 100  # mensagens por chunk
    seed: int = 7
    phone_number_id: str = MOCK_PHONE_NUMBER_ID
    waba_id: str = MOCK_WABA_ID
    display_number: str = MOCK_DISPLAY_NUMBER
    # M8.7 (ensaio). Zerados = arquivo idêntico ao do M8.3 (mesma semente, mesmos bytes).
    media_rate: float = 0.0  # fração de mensagens com mídia: metade referenciada, ¼ marcador, ¼ sem id
    bad_timestamps: int = 0  # itens com horário ilegível (inválidos) e outros tantos no futuro
    duplicate_chunks: int = 0  # chunks repetidos byte a byte no arquivo (mesmo SHA)
    repeats: int = 0  # mensagens repetidas em outro chunk (mesmo wamid)


@dataclass(frozen=True)
class Expected:
    """O que o arquivo contém, para os testes conferirem contagens × linhas."""

    items: int
    distinct_messages: int
    invalid: int
    opt_out_requests: int  # do contato ou de direção desconhecida (viram candidato)
    unknown_direction: int
    chunks: int
    media: dict[str, int] | None = None  # referenced / unavailable_placeholder / unavailable_no_media_id
    future: int = 0
    repeated_chunk_items: int = 0


def thread_phone(index: int) -> str:
    return f"552199{index:07d}"


def generate(spec: Spec) -> tuple[bytes, Expected]:
    rng = random.Random(spec.seed)
    messages: list[tuple[str, dict[str, Any]]] = []
    opt_out = unknown = 0
    for t in range(spec.threads):
        phone = thread_phone(t)
        for m in range(spec.messages):
            wamid = f"wamid.SYNTH.{t}.{m}"
            item: dict[str, Any] = {
                "id": wamid,
                "timestamp": str(BASE_TS + t * 3600 + m * 60),
                "type": "text",
                "history_context": {"status": rng.choice(STATUSES)},
            }
            roll = rng.random()
            if roll < 0.35:
                item |= {"from": spec.display_number, "to": phone, "text": {"body": "Temos sim!"}}
            elif roll < 0.40:
                item["text"] = {"body": "SAIR"}  # sem `from`: direção desconhecida
                unknown += 1
                opt_out += 1
            elif roll < 0.45:
                item |= {"from": phone, "text": {"body": "SAIR"}}
                opt_out += 1
            else:
                item |= {"from": phone, "text": {"body": rng.choice(TEXTS)}}
            messages.append((phone, item))
    extra = random.Random(spec.seed + 1)  # sorteios do M8.7 sem mexer na sequência original
    media = dict.fromkeys(("referenced", "unavailable_placeholder", "unavailable_no_media_id"), 0)
    if spec.media_rate:
        for _, item in messages:
            if extra.random() >= spec.media_rate or item.get("text") == {"body": "SAIR"}:
                continue  # pedido de saída continua texto (a contagem de opt-outs não muda)
            roll = extra.random()
            item.pop("text", None)
            if roll < 0.5:
                item |= {
                    "type": "image",
                    "image": {"id": f"media.SYNTH.{item['id']}", "mime_type": "image/jpeg"},
                }
                media["referenced"] += 1
            elif roll < 0.75:
                item["type"] = "media_placeholder"
                media["unavailable_placeholder"] += 1
            else:
                item |= {"type": "document", "document": {"mime_type": "application/pdf"}}
                media["unavailable_no_media_id"] += 1
    distinct = len(messages)
    # A mesma mensagem em dois chunks (reentrega dentro do arquivo) e um item malformado.
    messages.append(messages[0])
    messages.append((thread_phone(0), {"from": thread_phone(0), "type": "text"}))
    invalid = 1
    for _ in range(spec.repeats):
        messages.append(messages[extra.randrange(distinct)])
    future = 0
    for n in range(spec.bad_timestamps):
        phone = thread_phone(n % spec.threads)
        bad = {"id": f"wamid.SYNTH.BAD.{n}", "timestamp": "ontem", "type": "text", "from": phone}
        late = {
            "id": f"wamid.SYNTH.FUT.{n}",
            "timestamp": str(FUTURE_TS + n),
            "type": "text",
            "from": phone,
        }
        messages += [(phone, bad | {"text": {"body": "Oi"}}), (phone, late | {"text": {"body": "Oi"}})]
        invalid += 2
        future += 1
    elements: list[dict[str, Any]] = []
    for start in range(0, len(messages), spec.chunk_size):
        threads: dict[str, list[dict[str, Any]]] = {}
        for phone, item in messages[start : start + spec.chunk_size]:
            threads.setdefault(phone, []).append(item)
        elements.append({"threads": [{"id": phone, "messages": items} for phone, items in threads.items()]})
    elements.append({"threads": []})  # fase vazia
    rng.shuffle(elements)
    repeated_chunk_items = 0
    for n in range(spec.duplicate_chunks):
        copy = elements[n % len(elements)]
        elements.append(copy)  # o MESMO objeto: depois de numerado, os dois saem byte a byte iguais
        repeated_chunk_items += sum(len(t["messages"]) for t in copy["threads"])
    distinct_elements = len(elements) - spec.duplicate_chunks
    for order, element in enumerate(elements[:distinct_elements], start=1):
        phase = min(2, (order - 1) * 3 // distinct_elements)
        progress = 100 if order == distinct_elements else order * 100 // distinct_elements
        element["metadata"] = {"phase": phase, "chunk_order": order, "progress": progress}
    rng.shuffle(elements)  # fora de ordem também no arquivo
    document = {
        "format": CANONICAL_FILE_FORMAT,
        "channel": {
            "phone_number_id": spec.phone_number_id,
            "waba_id": spec.waba_id,
            "display_phone_number": spec.display_number,
        },
        "history": elements,
    }
    body = json.dumps(document, ensure_ascii=False, sort_keys=True).encode()
    return body, Expected(
        len(messages),  # itens dos chunks DISTINTOS (o chunk repetido é registrado uma vez)
        distinct,
        invalid,
        opt_out,
        unknown,
        distinct_elements,
        media if spec.media_rate else None,
        future,
        repeated_chunk_items,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera histórico canônico sintético (fictício).")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=Spec.threads)
    parser.add_argument("--messages", type=int, default=Spec.messages)
    parser.add_argument("--chunk-size", type=int, default=Spec.chunk_size)
    parser.add_argument("--seed", type=int, default=Spec.seed)
    parser.add_argument("--media-rate", type=float, default=Spec.media_rate)
    parser.add_argument("--bad-timestamps", type=int, default=Spec.bad_timestamps)
    parser.add_argument("--duplicate-chunks", type=int, default=Spec.duplicate_chunks)
    parser.add_argument("--repeats", type=int, default=Spec.repeats)
    args = parser.parse_args(argv)
    body, expected = generate(
        Spec(
            args.threads,
            args.messages,
            args.chunk_size,
            args.seed,
            media_rate=args.media_rate,
            bad_timestamps=args.bad_timestamps,
            duplicate_chunks=args.duplicate_chunks,
            repeats=args.repeats,
        )
    )
    args.out.write_bytes(body)
    print(json.dumps({"out": str(args.out), "bytes": len(body), **expected.__dict__}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
