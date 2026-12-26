"""Profile-local plugin version exemptions（对齐 packages/boot/app-boot/src/profile-compatibility.ts）。"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

from filelock import FileLock, Timeout
from packaging.version import InvalidVersion, Version

from ..core.version import __version__
from .config_editor import DOCUMENT_LOCK_WAIT_SECONDS, _write_atomic

__all__ = [
    "PROFILE_COMPATIBILITY_FILENAME",
    "ProfileCompatibility",
    "read_profile_compatibility",
    "read_profile_version_exemptions",
    "set_profile_version_exemption",
    "validate_plugin_version_exemption",
    "runtime_version",
]

PROFILE_COMPATIBILITY_FILENAME = "compatibility.json"

_PACKAGE_NAME = re.compile(
    r"^(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*$", re.ASCII)


@dataclass(frozen=True)
class ProfileCompatibility:
    exemptions: dict[str, list[str]]
    warnings: list[str]
    rewritable: bool


def runtime_version() -> str:
    return __version__


def is_exact_plugin_version(value: str) -> bool:
    try:
        parsed = Version(value)
    except InvalidVersion:
        return False
    normalized = str(parsed)
    if parsed.is_prerelease:
        normalized = f"{parsed.base_version}-{parsed.pre}"
    if parsed.local is not None:
        normalized = f"{normalized}+{parsed.local}"
    return value == normalized


def validate_plugin_version_exemption(package_version: str,
                                      runtime_version_value: str) -> None:
    separator = package_version.rfind("@")
    if (separator <= 0
            or not _PACKAGE_NAME.match(package_version[:separator])
            or not is_exact_plugin_version(package_version[separator + 1:])
            or not is_exact_plugin_version(runtime_version_value)):
        raise ValueError(
            "Version exemptions require an exact npm package-name@version "
            "and an exact DSH runtime version")


def read_profile_compatibility(profile_dir: str) -> ProfileCompatibility:
    filename = os.path.join(profile_dir, PROFILE_COMPATIBILITY_FILENAME)
    unreadable = (
        lambda reason: ProfileCompatibility(
            exemptions={},
            warnings=[
                f"{filename} {reason}; treating the profile as having no exemptions"],
            rewritable=False,
        ))

    try:
        with open(filename, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return ProfileCompatibility(exemptions={}, warnings=[], rewritable=True)
    except OSError as error:
        return unreadable(f"cannot be read ({error})")

    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        return unreadable(f"is not valid JSON ({error})")

    if value is None or not isinstance(value, dict) or isinstance(value, list):
        return unreadable("must map exact package@version keys to DSH version lists")

    exemptions: dict[str, list[str]] = {}
    warnings: list[str] = []
    for key, versions in value.items():
        separator = key.rfind("@")
        if (separator <= 0
                or not _PACKAGE_NAME.match(key[:separator])
                or not is_exact_plugin_version(key[separator + 1:])):
            warnings.append(
                f"{filename}: {json.dumps(key)} is not an exact package-name@version "
                "key; the record is ignored")
            continue
        if (not isinstance(versions, list)
                or not all(isinstance(item, str) and is_exact_plugin_version(item)
                           for item in versions)):
            warnings.append(
                f"{filename}: {key} must contain a list of exact DSH versions; "
                "the record is ignored")
            continue
        exemptions[key] = list(versions)
    return ProfileCompatibility(
        exemptions=exemptions, warnings=warnings, rewritable=len(warnings) == 0)


def read_profile_version_exemptions(profile_dir: str) -> dict[str, list[str]]:
    return dict(read_profile_compatibility(profile_dir).exemptions)


def set_profile_version_exemption(profile_dir: str, package_version: str,
                                  runtime_version_value: str, enabled: bool,
                                  accept_risk: bool) -> bool:
    validate_plugin_version_exemption(package_version, runtime_version_value)
    if enabled and not accept_risk:
        raise ValueError(
            "Incompatible plugins may cause crashes or data loss. To grant this "
            "exact-version exemption, explicitly acknowledge the risk "
            "(acceptRisk: true).")
    current = runtime_version()
    if enabled and runtime_version_value != current:
        raise ValueError(
            f"Cannot approve DSH {runtime_version_value}: this application runs "
            f"DSH {current}. Use --dsh-version {current}.")

    os.makedirs(profile_dir, exist_ok=True)
    filename = os.path.join(profile_dir, PROFILE_COMPATIBILITY_FILENAME)
    lock_path = os.path.join(profile_dir, "package.json")
    try:
        with FileLock(lock_path + ".lock", timeout=DOCUMENT_LOCK_WAIT_SECONDS):
            return _set_exemption_locked(
                profile_dir, filename, package_version, runtime_version_value,
                enabled)
    except Timeout:
        raise RuntimeError(
            f"plugin-manager: timed out acquiring profile lock: {lock_path}") from None


def _set_exemption_locked(profile_dir: str, filename: str, package_version: str,
                          runtime_version_value: str, enabled: bool) -> bool:
    before = read_profile_compatibility(profile_dir)
    if not before.rewritable:
        raise ValueError(
            f"{PROFILE_COMPATIBILITY_FILENAME} must be repaired before exemptions "
            f"change:\n" + "\n".join(before.warnings))

    exemptions = dict(before.exemptions)
    versions = list(exemptions.get(package_version, []))
    if enabled:
        if runtime_version_value not in versions:
            versions.append(runtime_version_value)
        exemptions[package_version] = sorted(set(versions))
    else:
        retained = [item for item in versions if item != runtime_version_value]
        if retained:
            exemptions[package_version] = retained
        else:
            exemptions.pop(package_version, None)

    body = json.dumps(exemptions, indent=2) + "\n"
    try:
        with open(filename, encoding="utf-8") as handle:
            prior_text = handle.read()
    except FileNotFoundError:
        prior_text = ""
    if prior_text == body:
        return False
    _write_atomic(filename, body)
    return True