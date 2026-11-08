"""Perfil d360_production_direct (cliente direto): boot, autenticação, separação de modalidades e canal.

Tudo com Settings isolado do .env e ids fictícios. Nenhuma chamada externa.
"""

import base64
import copy
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError
from starlette.datastructures import Headers

from app.core.config import Settings, WebhookAuthProfile
from app.models.enums import QuarantineReason
from app.webhooks.auth import authenticate
from app.webhooks.channel import channel_problem, channel_verdict
from tests.helpers import (
    D360_DIRECT,
    D360_PROD,
    D360_SANDBOX,
    DIRECT_PHONE_NUMBER_ID,
    DIRECT_WABA_ID,
    WEBHOOK_BASIC_PASS,
    WEBHOOK_SIGNING_SECRET,
    build_settings,
)

BODY = b'{"object":"whatsapp_business_account"}'
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "webhooks"


def basic(user: str = "disparador", password: str = WEBHOOK_BASIC_PASS) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def sign(body: bytes = BODY) -> str:
    return hmac.new(WEBHOOK_SIGNING_SECRET.encode(), body, hashlib.sha256).hexdigest()


def headers(*pairs: tuple[str, str]) -> Headers:
    return Headers(raw=[(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in pairs])


def direct(**overrides: Any) -> Settings:
    return build_settings(**{**D360_DIRECT, **overrides})


# ---------------- boot e derivação do perfil ----------------


def test_direct_profile_is_derived() -> None:
    assert direct().webhook_auth_profile is WebhookAuthProfile.D360_PRODUCTION_DIRECT
    assert direct(app_env="production").webhook_auth_profile is WebhookAuthProfile.D360_PRODUCTION_DIRECT


def test_partner_stays_the_default_and_keeps_hmac() -> None:
    settings = build_settings(**D360_PROD)
    assert settings.d360_client_type == "partner"
    assert settings.webhook_auth_profile is WebhookAuthProfile.D360_PRODUCTION


def test_direct_does_not_change_the_sandbox_profile() -> None:
    settings = build_settings(**D360_SANDBOX, d360_client_type="direct")
    assert settings.webhook_auth_profile is WebhookAuthProfile.D360_SANDBOX


def test_boot_requires_support_confirmation() -> None:
    with pytest.raises(ValidationError, match="D360_DIRECT_WEBHOOK_CONFIRMED"):
        direct(d360_direct_webhook_confirmed=False)


def test_boot_refuses_mixing_direct_with_signing_secret() -> None:
    with pytest.raises(ValidationError, match="não se misturam"):
        direct(d360_webhook_signing_secret=WEBHOOK_SIGNING_SECRET)


@pytest.mark.parametrize("field", ["d360_phone_number_id", "d360_waba_id"])
@pytest.mark.parametrize(
    "value", ["", "   ", "SYNTHETIC_PHONE_NUMBER_ID", "1234", "12345 ", "1" * 33, "１２３４５６"]
)
def test_boot_requires_numeric_channel(field: str, value: str) -> None:
    with pytest.raises(ValidationError, match=field.upper()):
        direct(**{field: value})


@pytest.mark.parametrize(
    "overrides",
    [
        {"webhook_basic_pass": "x" * 31},
        {"webhook_basic_pass": "gere-" + "x" * 40},
        {"webhook_basic_user": ""},
        {"webhook_basic_user": "dis:parador"},
    ],
)
def test_boot_requires_strong_basic(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="WEBHOOK_BASIC"):
        direct(**overrides)


@pytest.mark.parametrize(
    "update",
    [
        {"d360_direct_webhook_confirmed": False},
        {"d360_webhook_signing_secret": WEBHOOK_SIGNING_SECRET},
        {"d360_phone_number_id": ""},
        {"d360_waba_id": "abc"},
    ],
    ids=["sem-confirmacao", "com-segredo-hmac", "sem-numero", "waba-invalida"],
)
def test_incomplete_direct_never_authenticates_without_validators(update: dict[str, Any]) -> None:
    """model_copy pula os validadores: o perfil cai em DISABLED, nunca no de parceiro, e não aceita Basic."""
    if "d360_webhook_signing_secret" in update:
        update = {"d360_webhook_signing_secret": SecretStr(update["d360_webhook_signing_secret"])}
    settings = direct().model_copy(update=update)
    assert settings.webhook_auth_profile is WebhookAuthProfile.DISABLED
    assert authenticate(settings, headers(("authorization", basic())), BODY) == "profile_disabled"


def test_boot_error_text_never_shows_secrets_or_ids() -> None:
    with pytest.raises(ValidationError) as caught:
        direct(webhook_basic_pass="senha-curta-secreta", d360_phone_number_id="ID-SECRETO")
    text = str(caught.value)
    assert "senha-curta-secreta" not in text
    assert "ID-SECRETO" not in text


# ---------------- autenticação ----------------


def test_valid_basic_authenticates() -> None:
    assert authenticate(direct(), headers(("authorization", basic())), BODY) is None


@pytest.mark.parametrize(
    ("pairs", "reason"),
    [
        ((), "basic_missing"),
        ((("authorization", basic(password="senha-errada-com-tamanho-parecido-0000")),), "basic_invalid"),
        ((("authorization", basic(user="outro")),), "basic_invalid"),
        ((("authorization", "Bearer abc"),), "basic_invalid"),
        ((("authorization", "Basic !!!"),), "basic_invalid"),
        ((("authorization", basic()), ("authorization", basic())), "basic_invalid"),
    ],
    ids=["ausente", "senha-errada", "usuario-errado", "outro-esquema", "base64-invalido", "duplicado"],
)
def test_invalid_basic_is_refused(pairs: tuple[tuple[str, str], ...], reason: str) -> None:
    assert authenticate(direct(), headers(*pairs), BODY) == reason


# ---------------- separação entre modalidades ----------------


def test_other_modalities_never_authenticate_the_direct_profile() -> None:
    settings = direct()
    assert authenticate(settings, headers(("x-360dialog-signature", sign())), BODY) == "basic_missing"
    assert authenticate(settings, headers(("x-mock-token", WEBHOOK_BASIC_PASS)), BODY) == "basic_missing"


def test_signature_header_is_ignored_by_the_direct_profile() -> None:
    """Sem segredo configurado, a assinatura não soma nem subtrai: só o Basic decide."""
    settings = direct()
    with_bad_signature = headers(("authorization", basic()), ("x-360dialog-signature", "0" * 64))
    assert authenticate(settings, with_bad_signature, BODY) is None


def test_direct_credentials_do_not_open_the_partner_profile() -> None:
    partner = build_settings(**D360_PROD)
    assert authenticate(partner, headers(("authorization", basic())), BODY) == "signature_missing"


def test_basic_does_not_open_the_mock_profile() -> None:
    mock = build_settings(webhook_basic_pass=WEBHOOK_BASIC_PASS)
    assert authenticate(mock, headers(("authorization", basic())), BODY) == "mock_token_missing"


# ---------------- vínculo com o canal ----------------


def envelope(*changes: dict[str, Any], waba: str = DIRECT_WABA_ID) -> dict[str, Any]:
    return {"object": "whatsapp_business_account", "entry": [{"id": waba, "changes": list(changes)}]}


def messages_change(phone: str = DIRECT_PHONE_NUMBER_ID, field: str = "messages") -> dict[str, Any]:
    return {
        "field": field,
        "value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": phone}, "statuses": []},
    }


def problem(payload: dict[str, Any]) -> str | None:
    return channel_problem(payload, phone_number_id=DIRECT_PHONE_NUMBER_ID, waba_id=DIRECT_WABA_ID)


def verdict(payload: dict[str, Any]) -> tuple[QuarantineReason, str] | None:
    return channel_verdict(payload, phone_number_id=DIRECT_PHONE_NUMBER_ID, waba_id=DIRECT_WABA_ID)


def test_matching_channel_has_no_problem() -> None:
    assert problem(envelope(messages_change())) is None


OTHER_PHONE = "100000000000009"
OTHER_WABA = "200000000000009"
MISMATCH = QuarantineReason.CHANNEL_MISMATCH
FORMAT = QuarantineReason.INVALID_FORMAT


@pytest.mark.parametrize(
    ("payload", "quarantine", "reason"),
    [
        # divergência comprovada: o envelope declara outro canal
        (envelope(messages_change(phone=OTHER_PHONE)), MISMATCH, "phone_number_mismatch"),
        (envelope(messages_change(), waba=OTHER_WABA), MISMATCH, "waba_mismatch"),
        (envelope(messages_change(), messages_change(phone=OTHER_PHONE)), MISMATCH, "phone_number_mismatch"),
        (envelope(messages_change(phone=" " + DIRECT_PHONE_NUMBER_ID)), MISMATCH, "phone_number_mismatch"),
        # formato que impede verificar o canal: nunca vira channel_mismatch
        ({**envelope(messages_change()), "object": "page"}, FORMAT, "unexpected_object"),
        ({"object": "whatsapp_business_account", "entry": []}, FORMAT, "no_entries"),
        ({"object": "whatsapp_business_account"}, FORMAT, "no_entries"),
        ({"object": "whatsapp_business_account", "entry": ["x"]}, FORMAT, "malformed_entry"),
        (
            {"object": "whatsapp_business_account", "entry": [{"changes": [messages_change()]}]},
            FORMAT,
            "waba_id_missing",
        ),
        (envelope(), FORMAT, "no_changes"),
        (envelope({"field": "messages"}), FORMAT, "malformed_change"),
        (envelope({"value": {}}), FORMAT, "malformed_change"),
        (envelope({"field": "messages", "value": {"statuses": []}}), FORMAT, "metadata_missing"),
        (envelope({"field": "smb_message_echoes", "value": {}}), FORMAT, "metadata_missing"),
        (envelope({"field": "messages", "value": {"metadata": "x"}}), FORMAT, "malformed_metadata"),
        (envelope({"field": "messages", "value": {"metadata": {}}}), FORMAT, "phone_number_id_missing"),
        (envelope(messages_change(phone=int(DIRECT_PHONE_NUMBER_ID))), FORMAT, "phone_number_id_missing"),  # type: ignore[arg-type]
    ],
)
def test_channel_verdicts(payload: dict[str, Any], quarantine: QuarantineReason, reason: str) -> None:
    assert problem(payload) == reason
    assert verdict(payload) == (quarantine, reason)


def test_proven_mismatch_wins_over_format_problem_anywhere_in_envelope() -> None:
    """Um change malformado antes de um change de outro número não esconde a divergência."""
    payload = envelope({"field": "messages"}, messages_change(phone=OTHER_PHONE))
    assert verdict(payload) == (MISMATCH, "phone_number_mismatch")
    payload = envelope(messages_change())
    payload["entry"].insert(0, "x")
    payload["entry"].append({"id": OTHER_WABA, "changes": [messages_change()]})
    assert verdict(payload) == (MISMATCH, "waba_mismatch")


def test_matching_channel_has_no_verdict() -> None:
    assert verdict(envelope(messages_change())) is None


def test_second_entry_from_other_waba_is_caught() -> None:
    payload = envelope(messages_change())
    payload["entry"].append({"id": "200000000000009", "changes": [messages_change()]})
    assert problem(payload) == "waba_mismatch"


def test_waba_level_event_is_bound_by_entry_id() -> None:
    template = {"field": "message_template_status_update", "value": {"event": "APPROVED"}}
    assert problem(envelope(template)) is None
    assert problem(envelope(template, waba="200000000000009")) == "waba_mismatch"


def with_channel(data: Any) -> Any:
    """As fixtures usam ids SYNTHETIC_*: troca pelos do canal fictício configurado."""
    raw = json.dumps(data)
    return json.loads(
        raw.replace("SYNTHETIC_WABA_ID", DIRECT_WABA_ID).replace(
            "SYNTHETIC_PHONE_NUMBER_ID", DIRECT_PHONE_NUMBER_ID
        )
    )


META_FIXTURES = sorted(
    path
    for path in FIXTURES.glob("*.json")
    if json.loads(path.read_text()).get("object") == "whatsapp_business_account"
)


def test_meta_format_fixtures_are_covered() -> None:
    assert len(META_FIXTURES) == 11


@pytest.mark.parametrize("path", META_FIXTURES, ids=lambda path: path.stem)
def test_fixtures_of_the_configured_channel_pass(path: Path) -> None:
    data = json.loads(path.read_text())
    assert problem(with_channel(data)) is None
    # As mesmas fixtures, com os ids sintéticos originais, pertencem a outro canal.
    assert problem(copy.deepcopy(data)) in {"waba_mismatch", "phone_number_mismatch"}


def test_history_envelope_outside_meta_format_is_quarantined() -> None:
    data = json.loads((FIXTURES / "event_envelope_history.json").read_text())
    assert problem(with_channel(data)) == "unexpected_object"
