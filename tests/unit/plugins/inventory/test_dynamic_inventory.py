from __future__ import annotations

import pytest
import requests

from ansible.errors import AnsibleParserError
from ansible.inventory.data import InventoryData
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import inventory_loader

FQCN = 'patchmon.dynamic_inventory.dynamic_inventory'
URL = 'https://patchmon.example.com/api/v1/api/hosts'

HOSTS = {
    'hosts': [
        {'id': 'h1', 'hostname': 'web1', 'ip': '10.0.0.1', 'host_groups': [{'name': 'web'}, {'name': 'prod'}]},
        {'id': 'h2', 'hostname': 'db1', 'ip': '10.0.0.2', 'host_groups': [{'name': 'prod'}]},
        {'id': 'h3', 'ip': '10.0.0.3', 'host_groups': [{'name': 'prod'}]},
    ],
}


class FakeResponse:
    def __init__(self, payload=None, status=200):
        self.payload = payload
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError('%d error' % self.status)

    def json(self):
        if self.payload is None:
            raise ValueError('no JSON')
        return self.payload


@pytest.fixture(autouse=True)
def no_patchmon_env(monkeypatch):
    for var in ('PATCHMON_URL', 'PATCHMON_API_KEY', 'PATCHMON_API_SECRET', 'PATCHMON_VERIFY_SSL'):
        monkeypatch.delenv(var, raising=False)


class FakeApi(list):
    """Stands in for requests.get: records calls, raises ``error`` or returns ``response``."""

    response = FakeResponse(HOSTS)
    error = None

    def __call__(self, url, **kwargs):
        self.append(dict(kwargs, url=url))
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    monkeypatch.setattr(requests, 'get', fake)
    return fake


def run(tmp_path, config, name='patchmon.yml'):
    path = tmp_path / name
    path.write_text(config)
    plugin = inventory_loader.get(FQCN)
    assert plugin.verify_file(str(path))
    inventory = InventoryData()
    plugin.parse(inventory, DataLoader(), str(path), cache=False)
    return inventory


LEGACY = """
plugin: patchmon.dynamic_inventory
api_url: https://patchmon.example.com/api/v1/api/hosts
api_key: key
api_secret: secret
verify_ssl: false
"""


def groups_of(inventory, host):
    return sorted(g.name for g in inventory.get_host(host).get_groups() if g.name != 'all')


def test_legacy_config(tmp_path, api):
    inventory = run(tmp_path, LEGACY)

    assert sorted(inventory.hosts) == ['db1', 'web1']
    assert inventory.get_host('web1').vars['ansible_host'] == '10.0.0.1'
    assert groups_of(inventory, 'web1') == ['prod', 'web']
    assert groups_of(inventory, 'db1') == ['prod']
    call = api[0]
    assert call['url'] == URL
    assert call['verify'] is False
    assert call['timeout'] == 10
    assert (call['auth'].username, call['auth'].password) == ('key', 'secret')


def test_fqcn_plugin_name(tmp_path, api):
    inventory = run(tmp_path, LEGACY.replace('patchmon.dynamic_inventory\n', FQCN + '\n'))
    assert sorted(inventory.hosts) == ['db1', 'web1']


def test_env_only_config(tmp_path, api, monkeypatch):
    monkeypatch.setenv('PATCHMON_URL', URL)
    monkeypatch.setenv('PATCHMON_API_KEY', 'envkey')
    monkeypatch.setenv('PATCHMON_API_SECRET', 'envsecret')
    monkeypatch.setenv('PATCHMON_VERIFY_SSL', 'false')

    inventory = run(tmp_path, 'plugin: %s\ntimeout: 30\n' % FQCN)

    assert sorted(inventory.hosts) == ['db1', 'web1']
    call = api[0]
    assert call['url'] == URL
    assert (call['auth'].username, call['auth'].password) == ('envkey', 'envsecret')
    assert call['verify'] is False
    assert call['timeout'] == 30


def test_templated_config(tmp_path, api, monkeypatch):
    monkeypatch.setenv('MY_KEY', 'tplkey')
    monkeypatch.setenv('MY_SECRET', 'tplsecret')
    config = """
plugin: patchmon.dynamic_inventory
api_url: "{{ 'https://patchmon.example.com' ~ '/api/v1/api/hosts' }}"
api_key: "{{ lookup('env', 'MY_KEY') }}"
api_secret: "{{ lookup('env', 'MY_SECRET') }}"
"""
    run(tmp_path, config)

    call = api[0]
    assert call['url'] == URL
    assert (call['auth'].username, call['auth'].password) == ('tplkey', 'tplsecret')
    assert call['verify'] is True


@pytest.mark.parametrize('missing', ['api_url', 'api_key', 'api_secret'])
def test_required_options(tmp_path, api, missing):
    config = '\n'.join(line for line in LEGACY.splitlines() if not line.startswith(missing))
    with pytest.raises(AnsibleParserError, match="'%s' is required" % missing):
        run(tmp_path, config)
    assert not api


@pytest.mark.parametrize('name, content, expected', [
    ('patchmon.yml', LEGACY, True),
    ('inv.yaml', 'plugin: "%s"  # comment\n' % FQCN, True),
    ('patchmon.yml', 'plugin: ansible.builtin.constructed\n', False),
    ('patchmon.yml', 'plugin: patchmon.dynamic_inventory_other\n', False),
    ('patchmon.ini', LEGACY, False),
])
def test_verify_file(tmp_path, name, content, expected):
    path = tmp_path / name
    path.write_text(content)
    assert inventory_loader.get(FQCN).verify_file(str(path)) is expected


def test_http_error(tmp_path, api):
    api.response = FakeResponse(status=401)
    with pytest.raises(AnsibleParserError, match='failed to fetch API') as exc:
        run(tmp_path, LEGACY)
    assert 'secret' not in str(exc.value)


def test_connection_error(tmp_path, api):
    api.error = requests.ConnectionError('refused')
    with pytest.raises(AnsibleParserError, match='failed to fetch API'):
        run(tmp_path, LEGACY)


def test_invalid_json(tmp_path, api):
    api.response = FakeResponse(payload=None)
    with pytest.raises(AnsibleParserError, match='did not return valid JSON'):
        run(tmp_path, LEGACY)
