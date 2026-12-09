"""클리퍼 채널 레지스트리(channels.json) 로더.

채널마다: label(표시명), market(kr|global), lang, country, tags, queries.
  - market=kr     : 해외 소스 → 한국어 훅 + 한국어 번역 자막 (한국 시청자)
  - market=global : 해외 소스 → 영어 훅 + 영어 자막(전사 그대로, 번역 불필요)

업로드 OAuth/설정은 channels/<name>/ 에 그대로 있고(기존 구조), 이 파일은
클리퍼 전용 메타(주제·검색어·시장)만 담는다.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "channels.json"


def load_registry() -> dict:
    try:
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def get(channel: str) -> dict:
    """채널 설정. 없으면 kr 기본값(구 동작 호환)."""
    reg = load_registry()
    return reg.get(channel) or {
        "label": channel, "market": "kr", "lang": "ko", "country": "KR",
        "tags": [], "queries": [],
    }


def market(channel: str) -> str:
    return get(channel).get("market", "kr")


def all_channels() -> list[str]:
    return list(load_registry().keys())
