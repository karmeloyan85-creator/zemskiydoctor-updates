"""Обновления по запросу: подписанный каталог → проверенный установщик macOS.

Не читает Загрузки и не изменяет установленную программу. Без настроенного
канала не делает сетевых запросов. Установка только через интерфейс macOS.
"""
import base64
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import ssl
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_FEED = 64 * 1024
MAX_PACKAGE = 2 * 1024 ** 3
MAX_WAIT = 20 * 60


class UpdateRejected(Exception):
    """Каталог или пакет не прошёл проверку."""


@dataclass(frozen=True)
class Channel:
    url: str
    public_key: Path
    app_id: str
    installed_version: str


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    filename: str
    size: int
    sha256: str


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,8}(?:\.[0-9]{1,8}){0,2}', value):
        raise UpdateRejected('Не удалось проверить номер версии.')
    parts = tuple(map(int, value.split('.')))
    return parts + (0,) * (3 - len(parts))


def _https(url):
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme == 'https' and parsed.hostname and not parsed.username
                 and not parsed.password and not parsed.fragment and not parsed.query)
    except ValueError:
        valid = False
    if not valid:
        raise UpdateRejected('Адрес канала обновлений не прошёл проверку.')
    return url


_ALLOWED_REDIRECT_HOSTS = ('github.com', 'objects.githubusercontent.com', 'raw.githubusercontent.com')


class RedirectWhitelist(HTTPRedirectHandler):
    """Редирект разрешён только внутри GitHub; содержимое всё равно проверяется подписью и хешем."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            parsed = urlsplit(newurl)
            port = parsed.port
            valid = (parsed.scheme == 'https'
                     and port in (None, 443)
                     and (parsed.hostname in _ALLOWED_REDIRECT_HOSTS
                          or (parsed.hostname or '').endswith('.githubusercontent.com'))
                     and not parsed.username and not parsed.password)
        except ValueError:
            valid = False
        if not valid:
            raise UpdateRejected('Канал обновлений перенаправил запрос на посторонний адрес. Установка остановлена.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_https(url):
    try:
        return build_opener(RedirectWhitelist()).open(
            Request(_https(url), headers={'User-Agent': 'ZemskiyDoctor-Updates/1.0'}), timeout=15)
    except URLError as exc:
        if isinstance(getattr(exc, 'reason', None), ssl.SSLCertVerificationError):
            raise UpdateRejected(
                'Обновления не прошли проверку сертификатов Python. '
                'Запустите «Install Certificates.command» из папки Python или напишите Атому.'
            ) from exc
        raise


def load_channel(resources):
    resources = Path(resources)
    config = resources / 'update-channel.json'
    if not config.is_file():
        return None
    public_key = resources / 'update-public.pem'
    try:
        with config.open('rb') as f:
            raw = f.read(MAX_FEED + 1)
        if len(raw) > MAX_FEED or not public_key.is_file():
            raise ValueError
        data = json.loads(raw)
        with (resources.parent / 'Info.plist').open('rb') as f:
            info = plistlib.load(f)
        app_id = info['CFBundleIdentifier']
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{1,127}', app_id):
            raise ValueError
        version = info['CFBundleVersion']
        _version(version)
        return Channel(_https(data['url']), public_key, app_id, version)
    except (OSError, ValueError, TypeError, KeyError, plistlib.InvalidFileException) as exc:
        raise UpdateRejected('Канал обновлений настроен не полностью.') from exc


def select_release(envelope, feed_url, public_key, app_id, installed_version, *, now=None, repair=False):
    if not isinstance(envelope, bytes) or len(envelope) > MAX_FEED:
        raise UpdateRejected('Каталог обновлений повреждён.')
    feed_url = _https(feed_url)
    try:
        outer = json.loads(envelope)
        payload = base64.b64decode(outer['payload'], validate=True)
        signature = base64.b64decode(outer['signature'], validate=True)
        if not 128 <= len(signature) <= 1024 or not payload:
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise UpdateRejected('Каталог обновлений повреждён.') from exc
    with tempfile.TemporaryDirectory(prefix='zds-update-signature-') as directory:
        sig_path = Path(directory) / 'signature'
        sig_path.write_bytes(signature)
        probe = subprocess.run(['/usr/bin/openssl', 'dgst', '-sha256', '-verify', str(public_key),
                                '-signature', str(sig_path)], input=payload,
                               capture_output=True, timeout=10, check=False)
    if probe.returncode:
        raise UpdateRejected('Подпись каталога обновлений не подтверждена.')
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or set(data) != {'app_id', 'version', 'file', 'expires', 'size', 'sha256'}:
            raise ValueError
        filename = data['file']
        size, digest, expires = data['size'], data['sha256'], data['expires']
        if (data['app_id'] != app_id or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.pkg', filename)
                or type(size) is not int or not 0 < size <= MAX_PACKAGE
                or not re.fullmatch(r'[a-f0-9]{64}', digest)
                or type(expires) is not int or expires <= (time.time() if now is None else now)):
            raise ValueError
        new, current = _version(data['version']), _version(installed_version)
    except (ValueError, KeyError, TypeError) as exc:
        raise UpdateRejected('Каталог просрочен или не подходит для этой программы.') from exc
    if new < current or (new == current and not repair):
        return None
    return Release(data['version'], urljoin(feed_url, filename), filename, size, digest)


def check_for_update(channel, *, repair=False):
    with open_https(channel.url) as reply:
        envelope = reply.read(MAX_FEED + 1)
    return select_release(envelope, channel.url, channel.public_key, channel.app_id,
                          channel.installed_version, repair=repair)


def assess_macos_installer(path):
    verdict = subprocess.run(['/usr/sbin/spctl', '--assess', '--type', 'install', '--verbose=4', str(path)],
                             capture_output=True, timeout=60, check=False,
                             env={**os.environ, 'LC_ALL': 'C'})
    normalized = (verdict.stdout + verdict.stderr).splitlines()
    if verdict.returncode or b'source=Notarized Developer ID' not in normalized:
        raise UpdateRejected('macOS не подтвердила подпись установщика. Текущая версия не изменена.')


def prepare_installer(release, cache, *, assessor=assess_macos_installer):
    cache = Path(cache)
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(cache, 0o700)
    except OSError:
        pass
    if shutil.disk_usage(cache).free < release.size:
        raise UpdateRejected('Недостаточно места для загрузки обновления.')
    staging = Path(tempfile.mkdtemp(dir=cache, prefix='download-'))
    target = staging / release.filename
    try:
        size, digest, deadline = 0, hashlib.sha256(), time.monotonic() + MAX_WAIT
        with open_https(release.url) as reply, target.open('xb') as dst:
            chunk = reply.read(256 * 1024)
            while chunk:
                size += len(chunk)
                if size > release.size or time.monotonic() >= deadline:
                    raise UpdateRejected('Размер файла или время загрузки превысили допустимый предел.')
                digest.update(chunk)
                dst.write(chunk)
                chunk = reply.read(256 * 1024)
        if size != release.size or digest.hexdigest() != release.sha256:
            raise UpdateRejected('Файл обновления неполный или изменён. Текущая версия не изменена.')
        assessor(target)
        return target
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def open_macos_installer(path):
    # Запускает стандартный установщик с обычными подтверждениями macOS.
    subprocess.run(['/usr/bin/open', str(path)], timeout=10, check=True, capture_output=True)


def readable_error(exc):
    if isinstance(exc, UpdateRejected):
        return str(exc)
    if isinstance(exc, (URLError, TimeoutError, subprocess.TimeoutExpired)):
        return 'Не удалось связаться с каналом обновлений или завершить проверку. Текущая версия не изменена.'
    return 'Не удалось подготовить обновление. Текущая версия не изменена.'
