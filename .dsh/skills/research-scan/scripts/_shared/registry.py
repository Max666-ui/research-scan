"""Load the local source catalog and expose credential-safe metadata."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, fields
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
import sysconfig

import yaml

from .config import environment

SKILL_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = SKILL_ROOT / 'assets' / 'sources.registry.yaml'
ACCESS_TYPES = {'api', 'rss', 'atom', 'sitemap', 'html_list', 'manual'}
STATUSES = {'verified_working', 'requires_credential', 'verified_blocked', 'unverified'}


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    id: str
    label: str
    capability: str
    adapter: str | None
    implemented: bool
    roles: tuple[str, ...]
    materials: tuple[str, ...]
    access: str
    endpoint: str
    auth: str
    rate_limit: str
    pagination: str
    fields: tuple[str, ...]
    evidence_fields: tuple[str, ...]
    dedupe_key: str
    status: str
    priority: str
    legacy: bool = False
    aliases: tuple[str, ...] = ()
    credential: str | None = None
    credential_required: bool = False
    verified_at: str | None = None
    notes: str = ''

    @classmethod
    def from_row(cls, row):
        values = {field.name: row[field.name] for field in fields(cls) if field.name in row}
        for key in ('aliases', 'roles', 'materials', 'fields', 'evidence_fields'):
            values[key] = tuple(row.get(key, ()))
        return cls(**values)

    @property
    def credential_names(self):
        return credential_names(self.credential)


def registry_path() -> Path:
    if (SKILL_ROOT / 'scripts').is_dir():
        return DEFAULT_REGISTRY
    # Wheel data is installed outside site-packages. Its recorded location also
    # covers user installs, which use a different prefix from the interpreter.
    relative = Path('share/research-assistant/skills/research-scan/assets/sources.registry.yaml')
    try:
        package = distribution('research-assistant')
    except PackageNotFoundError:
        return Path(sysconfig.get_path('data')) / relative
    for entry in package.files or ():
        if entry.parts[-len(relative.parts):] == relative.parts:
            return Path(entry.locate()).resolve()
    return Path(sysconfig.get_path('data')) / relative


def load_registry(path: Path | None = None) -> dict:
    path = Path(path) if path is not None else registry_path()
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError) as error:
        raise RegistryError(f'{path}：无法读取来源注册表（{error}）') from None
    except yaml.YAMLError as error:
        mark = getattr(error, 'problem_mark', None)
        location = f':{mark.line + 1}:{mark.column + 1}' if mark else ''
        raise RegistryError(f'{path}{location}：YAML 语法错误（{getattr(error, "problem", None) or type(error).__name__}）') from None
    if not isinstance(data, dict):
        raise RegistryError(f'{path}:1:1：来源注册表必须是 YAML 对象')
    return data


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def text_list(value, *, required=False):
    return isinstance(value, list) and (bool(value) or not required) and all(map(nonempty_text, value))


def credential_names(value):
    return tuple(name.strip() for name in value.split('/')) if isinstance(value, str) else ()


def validate_registry(registry: dict) -> list[dict]:
    from .capabilities import ADAPTERS, CAPABILITIES, WEB_ADAPTERS

    errors = []

    def issue(path, message):
        errors.append({'code': 'invalid_registry', 'path': path, 'message': message})

    def rows(key, id_field='id'):
        values = registry.get(key)
        if not isinstance(values, list) or not values:
            issue(key, '必须是非空数组')
            return
        seen = set()
        for index, row in enumerate(values):
            path = f'{key}[{index}]'
            if not isinstance(row, dict):
                issue(path, '必须是对象')
                continue
            identifier = row.get(id_field)
            if not nonempty_text(identifier) or identifier in seen:
                issue(f'{path}.{id_field}', '必须是非空且唯一的标识符')
            else:
                seen.add(identifier)
            yield path, row

    if type(registry.get('version')) is not int or registry['version'] != 2:
        issue('version', 'version 必须为整数 2')
    credentials = set()
    for path, row in rows('credentials', 'name'):
        if nonempty_text(row.get('name')):
            credentials.add(row['name'])
        if type(row.get('required')) is not bool:
            issue(f'{path}.required', '必须是布尔值')

    # Reserve all IDs before checking aliases so an alias cannot shadow a later row.
    source_rows = list(rows('sources'))
    names = {row['id'] for _, row in source_rows if nonempty_text(row.get('id'))}
    for path, row in source_rows:
        for key in ('label', 'endpoint', 'auth', 'rate_limit', 'pagination', 'dedupe_key'):
            if not nonempty_text(row.get(key)):
                issue(f'{path}.{key}', '必须是非空字符串')
        capability_id = row.get('capability')
        spec = CAPABILITIES.get(capability_id) if isinstance(capability_id, str) else None
        if spec is None:
            issue(f'{path}.capability', '必须是已注册的 capability')
        materials = row.get('materials')
        allowed_materials = set(spec.materials) if spec else set()
        # The curated Apple feed lists papers as well as reports. This is catalog
        # metadata for that feed only; web plans still use the web capability's materials.
        if capability_id == 'web_tracking' and row.get('id') == 'apple_ml':
            allowed_materials.add('paper')
        if not text_list(materials, required=True) or (spec and set(materials).difference(allowed_materials)):
            issue(f'{path}.materials', '必须是此 capability 的非空材料列表')
        for key in ('roles', 'fields', 'evidence_fields'):
            if not text_list(row.get(key), required=(key == 'roles')):
                issue(f'{path}.{key}', '必须是字符串数组，roles 不能为空')
        aliases = row.get('aliases', [])
        if not text_list(aliases):
            issue(f'{path}.aliases', '必须是字符串数组')
        else:
            for alias in aliases:
                if alias in names:
                    issue(f'{path}.aliases', f'来源 ID 或别名重复：{alias}')
                names.add(alias)
        for key, options in (('access', ACCESS_TYPES), ('status', STATUSES), ('priority', {'P0', 'P1', 'P2'})):
            value = row.get(key)
            if not isinstance(value, str) or value not in options:
                issue(f'{path}.{key}', f'必须是 {"/".join(sorted(options))} 之一')

        implemented = row.get('implemented')
        if type(implemented) is not bool:
            issue(f'{path}.implemented', '必须是布尔值')
        adapter = row.get('adapter')
        if 'adapter' not in row or (adapter is not None) != (implemented is True):
            issue(f'{path}.adapter', '只有已接入的来源必须指定 adapter')
        elif implemented is True:
            supported = ()
            if spec and spec.implemented:
                if spec.id == 'web_tracking':
                    access = row.get('access')
                    supported = (WEB_ADAPTERS.get(access),) if isinstance(access, str) else ()
                else:
                    supported = spec.sources
            if not isinstance(adapter, str) or adapter not in ADAPTERS or adapter not in supported:
                issue(f'{path}.adapter', '必须是此 capability 支持的已接入 adapter')
        legacy = row.get('legacy', False)
        if type(legacy) is not bool or (legacy and (implemented is not True or row.get('priority') == 'P0')):
            issue(f'{path}.legacy', 'legacy 必须是布尔值，且兼容来源必须已接入、优先级低于 P0')

        credential = row.get('credential')
        if (credential is None and row.get('auth') != 'none') or (
                credential is not None and (not nonempty_text(credential) or
                                            set(credential_names(credential)).difference(credentials))):
            issue(f'{path}.credential', '有认证的来源必须引用已登记的凭据，可用 / 分隔')
        if type(row.get('credential_required', False)) is not bool:
            issue(f'{path}.credential_required', '必须是布尔值')
        for key, default in (('verified_at', None), ('notes', '')):
            value = row.get(key, default)
            if not isinstance(value, str) and not (key == 'verified_at' and value is None):
                issue(f'{path}.{key}', '必须是字符串')

    for path, row in rows('watch_targets'):
        if row.get('kind') not in ('repo', 'org'):
            issue(f'{path}.kind', '必须是 repo 或 org')
        if not text_list(row.get('events'), required=True):
            issue(f'{path}.events', '必须是非空字符串数组')
        if not nonempty_text(row.get('target')):
            issue(f'{path}.target', '必须是非空字符串')
    return errors


def sources_for(registry: dict, capability: str) -> list[Source]:
    return [Source.from_row(row) for row in registry['sources'] if row['capability'] == capability]


def source_by_id(registry: dict, source_id: str) -> Source | None:
    row = next((row for row in registry['sources'] if row['id'] == source_id), None)
    return Source.from_row(row) if row else None


def resolve_source_id(registry: dict, name: str, capability: str | None = None) -> Source | None:
    for row in registry['sources']:
        if capability is not None and row['capability'] != capability:
            continue
        if row['id'] == name or name in row.get('aliases', ()):
            return Source.from_row(row)
    return None


def public_summary(registry: dict) -> dict:
    version = registry.get('version')
    result = {'ok': False, 'command': 'sources',
              'registry': {'version': version if type(version) is int else None, 'path': str(registry_path())},
              'errors': validate_registry(registry)}
    if result['errors']:
        return result
    sources = [Source.from_row(row) for row in registry['sources']]
    public_fields = ('id', 'label', 'capability', 'access', 'auth', 'status',
                     'implemented', 'legacy', 'priority', 'credential', 'endpoint')
    credential_rows = registry['credentials']
    env = environment(settings={row['name'] for row in credential_rows})
    return {**result, 'ok': True,
            'counts': {'total': len(sources), 'implemented': sum(s.implemented for s in sources),
                       'legacy': sum(s.legacy for s in sources),
                       'by_capability': dict(Counter(s.capability for s in sources)),
                       'by_status': dict(Counter(s.status for s in sources))},
            'sources': [{key: getattr(source, key) for key in public_fields} for source in sources],
            'credentials': {row['name']: {'configured': bool(env.get(row['name'])), 'required': row['required'],
                            'sources': [s.id for s in sources if row['name'] in s.credential_names]}
                            for row in credential_rows}}
