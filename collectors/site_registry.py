from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence


LoginHandler = Callable[[Any, Any, "SiteConfig"], dict[str, Any]]
ActionHandler = Callable[[Any, Any, "SiteConfig"], dict[str, Any]]


@dataclass(frozen=True)
class SiteConfig:
    key: str
    display_name: str
    start_url: str
    output_filename: str
    domain_keywords: tuple[str, ...]
    success_url_keywords: tuple[str, ...]
    login_url_keywords: tuple[str, ...]
    login_handler: LoginHandler
    actions: Mapping[str, ActionHandler] = field(default_factory=dict)

    def public_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "display_name": self.display_name,
            "start_url": self.start_url,
            "output_filename": self.output_filename,
            "domain_keywords": self.domain_keywords,
            "success_url_keywords": self.success_url_keywords,
            "login_url_keywords": self.login_url_keywords,
            "actions": sorted(self.actions.keys()),
        }


def get_site_registry() -> dict[str, SiteConfig]:
    from .sites.oceanengine import CONFIG as oceanengine
    from .sites.oceanengine import QIQI_CONFIG as oceanengine_qiqi
    from .sites.tencent_ads import CONFIG as tencent_ads
    from .sites.yixikeji import CONFIG as yixikeji, XINQUXIAN_CONFIG as yixikeji_xinquxian

    configs = [yixikeji, yixikeji_xinquxian, tencent_ads, oceanengine, oceanengine_qiqi]
    return {config.key: config for config in configs}


def resolve_sites(site_keys: Sequence[str] | None = None) -> list[SiteConfig]:
    registry = get_site_registry()

    if not site_keys:
        return list(registry.values())

    unknown = [key for key in site_keys if key not in registry]
    if unknown:
        raise KeyError(f"未知站点：{', '.join(unknown)}")

    return [registry[key] for key in site_keys]
