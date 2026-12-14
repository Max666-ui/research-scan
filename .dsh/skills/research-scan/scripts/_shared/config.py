"""Load project-local API settings without evaluating shell commands."""

import os
import shlex
from pathlib import Path


SETTINGS = {"OPENALEX_API_KEY", "S2_API_KEY", "GITHUB_TOKEN", "HF_TOKEN"}
COMPETITION_SETTINGS = {"KAGGLE_USERNAME", "KAGGLE_KEY", "AICROWD_TOKEN"}


def environment(base=None, path=None, *, settings=SETTINGS):
    path = Path.cwd() / ".env" if path is None else Path(path)
    values = {}
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            name, separator, raw = line.strip().removeprefix("export ").partition("=")
            if not separator or name.strip() not in settings:
                continue
            try:
                parts = shlex.split(raw, comments=True)
                if len(parts) > 1:
                    raise ValueError
            except ValueError:
                raise ValueError(f".env 第 {number} 行格式不正确") from None
            if parts and parts[0]:
                values[name.strip()] = parts[0]
    overrides = os.environ if base is None else base
    values.update({name: value for name, value in overrides.items() if name in settings})
    placeholders = {"替换成你自己的令牌", "替换成你自己的密钥", "你的Kaggle用户名", "你的Legacy_API_Key",
                    "your_openalex_api_key", "your_semantic_scholar_api_key", "your_github_token",
                    "your_hugging_face_read_token", "your_kaggle_username", "your_legacy_kaggle_key"}
    return {key: value.strip() for key, value in values.items()
            if value.strip() and value.strip() not in placeholders}
