from __future__ import annotations
import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

def compact(value: str) -> str:
    return " ".join(value.split())


def normalized(value: str) -> str:
    ascii_like = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", ascii_like))


def web_url(value: str | None) -> str | None:
    if value and not re.search(r"[\s<>]", value):
        try:
            parsed = urlparse(value)
            parsed.port  # Validate a nonnumeric/out-of-range port as well as the hostname.
        except ValueError:
            return None
        if parsed.scheme in {"https", "http"} and parsed.hostname and not parsed.username:
            return value
    return None


@dataclass(frozen=True)
class Window:
    start: str
    end: str
    zone: str = "Asia/Shanghai"

    def __post_init__(self):
        if not all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) for day in (self.start, self.end)):
            raise ValueError("日期须为 YYYY-MM-DD")
        if date.fromisoformat(self.start) > date.fromisoformat(self.end):
            raise ValueError("开始日期晚于结束日期")
        ZoneInfo(self.zone)

    def contains(self, value: str | None) -> bool | None:
        if not value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return None
        try:
            date.fromisoformat(value)
        except ValueError:
            return None
        return self.start <= value <= self.end

    def day_for_timestamp(self, value: str | None) -> str | None:
        if not value:
            return None
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if stamp.tzinfo is None:
            return None
        return stamp.astimezone(ZoneInfo(self.zone)).date().isoformat()

    def split(self) -> tuple[Window, ...]:
        start, end = map(date.fromisoformat, (self.start, self.end))
        if start == end:
            return ()
        mid = start + (end - start) // 2
        return (
            Window(self.start, mid.isoformat(), self.zone),
            Window((mid + timedelta(days=1)).isoformat(), self.end, self.zone),
        )



def dimensions(path: Path) -> dict:
    """Load an explicit config for source integrations; no packaged topics exist."""
    import yaml

    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError("维度配置不是有效的 YAML") from error
    return validate_dimensions(config)


def validate_dimensions(config):
    if not isinstance(config, dict) or not isinstance(config.get("dimensions"), list) or not config["dimensions"]:
        raise ValueError("维度配置须包含非空的 dimensions 列表")
    seen = set()
    names = set()
    for item in config["dimensions"]:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) and item[key].strip() for key in ("id", "name", "criterion")
        ):
            raise ValueError("每个维度须包含 id、name、criterion")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", item["id"]) or item["id"] in seen:
            raise ValueError("维度 ID 须为小写英文标识符且唯一")
        if normalized(item["name"]) in names:
            raise ValueError("维度名称不能重复")
        terms = item.get("terms")
        if not isinstance(terms, list) or not terms or any(
            not isinstance(term, str) or not normalized(term) for term in terms
        ):
            raise ValueError("每个维度须至少填写一个非空检索词")
        seen.add(item["id"])
        names.add(normalized(item["name"]))
    return config


def select_dimensions(config, ids):
    if not isinstance(ids, list) or not ids or any(not isinstance(item, str) for item in ids):
        raise ValueError("请至少选择一个检索维度")
    available = {item["id"] for item in config["dimensions"]}
    if set(ids).difference(available):
        raise ValueError("存在未知维度，请刷新维度列表后重试")
    return {**config, "dimensions": [item for item in config["dimensions"] if item["id"] in ids]}


def stable_id(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:20]


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


