"""Guarda P0: nenhum telefone BR fora dos blocos sintéticos entra no repositório.

Percorre os arquivos de texto do repositório (versionados e novos não ignorados) e recusa todo número com
forma de telefone BR cujo assinante não esteja num bloco sintético da allowlist. Este arquivo não guarda
número real nem hash de número real: um telefone se descobre por força bruta a partir do hash.

Os números sintéticos servem só para testes e exemplos. Nenhum deles pode ser destinatário de envio real.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

# DDDs válidos no Brasil (Anatel). Número com DDD inexistente não tem forma de telefone e não é checado.
VALID_DDDS = frozenset(
    {11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 24, 27, 28, 31, 32, 33, 34, 35, 37, 38, 41, 42, 43}
    | {44, 45, 46, 47, 48, 49, 51, 53, 54, 55, 61, 62, 63, 64, 65, 66, 67, 68, 69, 71, 73, 74, 75, 77}
    | {79, 81, 82, 83, 84, 85, 86, 87, 88, 89, 91, 92, 93, 94, 95, 96, 97, 98, 99}
)

# Blocos sintéticos: os 4 primeiros dígitos do assinante de 8 dígitos (sem o 9º dígito). Bloco novo só com
# decisão explícita; nunca inclua aqui o bloco de um número real.
SYNTHETIC_BLOCKS = frozenset(
    {str(d) * 4 for d in range(10)}
    | {"1234", "8765", "9876", "8600", "8700", "8710", "8799", "9000", "9300", "9310", "9444"}
)

# Telefone BR: DDI 55 opcional, prefixo de longa distância opcional (0, 0xx ou 0 + operadora), DDD (com ou
# sem parênteses), 9º dígito opcional e 8 dígitos. Separador: até 2 entre espaço, ponto, hífen e barra.
_SEP = r"[ .\-/]{0,2}"
PHONE_RE = re.compile(
    rf"(?<![\w.])(\+?55{_SEP})?(0(?:xx|XX|\d\d)?{_SEP})?(\(?)(\d{{2}})\)?{_SEP}(9?)(\d{{4}}){_SEP}(\d{{4}})(?!\w)"
)
# Celular local sem DDD, com hífen: 9xxxx-xxxx. Sem hífen (9 dígitos corridos) é genérico demais.
LOCAL_RE = re.compile(r"(?<![\w.\-/])9(\d{4})-(\d{4})(?![\w-])")

SKIPPED_SUFFIXES = frozenset(
    {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".woff", ".woff2", ".zip"}
)
SKIPPED_NAMES = frozenset({"package-lock.json", "requirements.lock.txt"})


def phone_problems(text: str) -> list[str]:
    """Telefones fora da allowlist, mascarados (só DDD e os 4 últimos dígitos)."""
    problems = []
    for match in PHONE_RE.finditer(text):
        ddi, prefix, paren, ddd, ninth, head, tail = match.groups()
        raw = match.group(0)
        if int(ddd) not in VALID_DDDS:
            continue
        if not ninth and (
            head[0] not in "6789" or not (ddi or prefix or paren or re.search(r"[ .\-/]", raw))
        ):
            continue  # sem o 9º dígito: só celular antigo (6-9) e nunca 10 dígitos corridos (timestamp)
        if head not in SYNTHETIC_BLOCKS:
            problems.append(f"DDD {ddd}, final {tail}")
    rest = PHONE_RE.sub(lambda m: "#" * len(m.group(0)), text)
    for head, tail in LOCAL_RE.findall(rest):
        if head not in SYNTHETIC_BLOCKS:
            problems.append(f"sem DDD, final {tail}")
    return problems


def repository_text_files() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode()
    files = []
    for name in filter(None, listed.split("\0")):
        path = ROOT / name
        if path.suffix.lower() in SKIPPED_SUFFIXES or path.name in SKIPPED_NAMES or not path.is_file():
            continue
        files.append(path)
    return files


def read_text(path: Path) -> str | None:
    try:
        return path.read_text("utf-8")
    except (UnicodeDecodeError, OSError):
        return None


requires_git = pytest.mark.skipif(
    not (ROOT / ".git").exists() or shutil.which("git") is None, reason="fora de um checkout git"
)


@pytest.mark.parametrize(
    "text",
    [
        "5521987654101",
        "+55 (21) 98765-4101",
        "(21) 98765-4101",
        "21987654101",
        "552187654101",
        "(21) 8765-4101",
        "5521900000001",
        "+55 11 99999-0000",
    ],
)
def test_synthetic_phones_pass(text: str) -> None:
    assert phone_problems(text) == []


# Exemplos fora da allowlist montados em tempo de execução, para o próprio arquivo não acionar a guarda.
HEAD, TAIL, LEGACY = "1357", "2468", "7531"


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("55219{h}{t}", "DDD 21, final {t}"),
        ("+55 (21) 9{h}-{t}", "DDD 21, final {t}"),
        ("(21) 9{h}-{t}", "DDD 21, final {t}"),
        ("219{h}{t}", "DDD 21, final {t}"),
        ("+55 31 9{h} {t}", "DDD 31, final {t}"),
        ("5521{l}{t}", "DDD 21, final {t}"),  # 12 dígitos, sem o 9º dígito
        ("(11) {l}-{t}", "DDD 11, final {t}"),
        ("021 9{h}-{t}", "DDD 21, final {t}"),  # prefixo de longa distância
        ("0xx21 9{h}-{t}", "DDD 21, final {t}"),
        ("0 15 21 9{h}-{t}", "DDD 21, final {t}"),  # com operadora
        ("(21)  9{h}-{t}", "DDD 21, final {t}"),  # espaço duplo
        ("21/9{h}-{t}", "DDD 21, final {t}"),
        ("21.9{h}.{t}", "DDD 21, final {t}"),
        ("9{h}-{t}", "sem DDD, final {t}"),  # celular local sem DDD
    ],
)
def test_detects_phone_shapes(template: str, expected: str) -> None:
    text = template.format(h=HEAD, t=TAIL, l=LEGACY)
    assert phone_problems(f"telefone: {text};") == [expected.format(t=TAIL)]


@pytest.mark.parametrize(
    "text",
    [
        "1761750000",  # timestamp Unix
        "1761750000123",  # timestamp em ms
        "(20) 98765-0000",  # DDD inexistente
        "(21) 2345-6789",  # fixo
        "protocolo 2024-1234567",
        "pedido 4321-9876",
        "2024-1234",  # ano e número
        "v9.1234-5678",  # versão, não telefone
    ],
)
def test_ignores_non_phones(text: str) -> None:
    assert phone_problems(text) == []


@requires_git
def test_repository_has_only_synthetic_phones() -> None:
    found = {}
    for path in repository_text_files():
        text = read_text(path)
        if text is not None and (problems := phone_problems(text)):
            found[str(path.relative_to(ROOT))] = problems
    assert found == {}, (
        "Telefone fora dos blocos sintéticos (ver SYNTHETIC_BLOCKS). Troque por um número sintético; "
        f"nunca use telefone real em fixture, exemplo ou documento: {found}"
    )


@requires_git
@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext não instalado")
def test_repository_pdfs_have_only_synthetic_phones() -> None:
    found = {}
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.pdf"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode()
    for name in filter(None, listed.split("\0")):
        text = subprocess.run(["pdftotext", str(ROOT / name), "-"], capture_output=True, check=True).stdout
        if problems := phone_problems(text.decode("utf-8", "replace")):
            found[name] = problems
    assert found == {}, f"PDF com telefone fora dos blocos sintéticos: {found}"
