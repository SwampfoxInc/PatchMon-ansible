# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

DOCUMENTATION = r'''
name: dynamic_inventory
short_description: Dynamic inventory plugin that queries PatchMon HTTP API and exposes hosts as an Ansible inventory
description:
    - Reads hosts/groups/vars from a JSON HTTP API and exposes them as an Ansible inventory.
    - Option values may be Jinja templates, e.g. C({{ lookup('env', 'PATCHMON_API_KEY') }}).
options:
    plugin:
        description:
            - Name of the plugin. Both the short legacy name and the fully qualified name are accepted.
        required: true
        choices: ['patchmon.dynamic_inventory', 'patchmon.dynamic_inventory.dynamic_inventory']
    api_url:
        description:
            - URL of the API endpoint that returns JSON host data, e.g. C(https://patchmon.example.com/api/v1/api/hosts).
            - Required, either here or in the environment.
        type: str
        env:
            - name: PATCHMON_URL
    api_key:
        description:
            - API key (PatchMon Integration API token key).
            - Required, either here or in the environment.
        type: str
        env:
            - name: PATCHMON_API_KEY
    api_secret:
        description:
            - API secret (PatchMon Integration API token secret).
            - Required, either here or in the environment.
        type: str
        env:
            - name: PATCHMON_API_SECRET
    verify_ssl:
        description: Whether to verify SSL certificates when contacting the API.
        type: bool
        default: true
        env:
            - name: PATCHMON_VERIFY_SSL
    timeout:
        description: Timeout in seconds for the API request.
        type: int
        default: 10
author:
    - Steve Libonati (@slibonati)
'''

EXAMPLES = r'''
# Example inventory file (patchmon.yml) to enable this plugin:
# ---
# plugin: patchmon.dynamic_inventory
# api_url: http://localhost:3000/api/v1/api/hosts
# api_key: my_api_key
# api_secret: my_api_secret
# verify_ssl: false

# Credentials from the environment (PATCHMON_URL, PATCHMON_API_KEY, PATCHMON_API_SECRET):
# ---
# plugin: patchmon.dynamic_inventory.dynamic_inventory
'''

import re
from ansible.plugins.inventory import BaseInventoryPlugin
from ansible.errors import AnsibleParserError

try:
    import requests
    from requests.auth import HTTPBasicAuth
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

LEGACY_NAME = 'patchmon.dynamic_inventory'
FQCN = 'patchmon.dynamic_inventory.dynamic_inventory'
# A text match rather than a YAML parse: the config may hold vault-encrypted values.
PLUGIN_LINE = re.compile(r'''^plugin:\s*["']?(%s|%s)["']?\s*(#.*)?$''' % (re.escape(LEGACY_NAME), re.escape(FQCN)), re.MULTILINE)


class InventoryModule(BaseInventoryPlugin):
    NAME = FQCN

    def verify_file(self, path):
        if not super(InventoryModule, self).verify_file(path) or not path.endswith(('.yaml', '.yml')):
            return False
        try:
            with open(path) as f:
                return bool(PLUGIN_LINE.search(f.read()))
        except (IOError, OSError, UnicodeDecodeError):
            return False

    def _get_templated_option(self, name):
        value = self.get_option(name)
        if isinstance(value, str) and self.templar.is_template(value):
            value = self.templar.template(value)
        return value

    def parse(self, inventory, loader, path, cache=True):
        super(InventoryModule, self).parse(inventory, loader, path)
        if not HAS_REQUESTS:
            raise AnsibleParserError("patchmon.dynamic_inventory: 'requests' library is required but not installed")

        # _read_config_data only accepts the names the plugin was loaded by (the FQCN);
        # existing configs use the short name.
        self._redirected_names = list(getattr(self, '_redirected_names', None) or [self.NAME]) + [LEGACY_NAME]
        self._read_config_data(path)

        api_url = self._get_templated_option('api_url')
        api_key = self._get_templated_option('api_key')
        api_secret = self._get_templated_option('api_secret')
        verify_ssl = self.get_option('verify_ssl')
        timeout = self.get_option('timeout')

        if not api_url:
            raise AnsibleParserError("patchmon.dynamic_inventory: 'api_url' is required in the inventory config")
        if not api_key:
            raise AnsibleParserError("patchmon.dynamic_inventory: 'api_key' is required in the inventory config")
        if not api_secret:
            raise AnsibleParserError("patchmon.dynamic_inventory: 'api_secret' is required in the inventory config")

        headers = {'Accept': 'application/json'}
        auth_object = HTTPBasicAuth(api_key, api_secret)

        try:
            resp = requests.get(api_url, headers=headers, timeout=timeout, verify=verify_ssl, auth=auth_object)
            resp.raise_for_status()
        except Exception as e:
            raise AnsibleParserError("patchmon.dynamic_inventory: failed to fetch API '{0}': {1}".format(api_url, e))

        try:
            payload = resp.json()
        except ValueError:
            raise AnsibleParserError("patchmon.dynamic_inventory: API did not return valid JSON")

        for entry in payload.get('hosts', []):
            name = entry.get('hostname')
            if not name:
                continue  # Skip entries without hostname

            self.inventory.add_host(name)

            addr = entry.get('ip')
            if addr:
                self.inventory.set_variable(name, 'ansible_host', addr)

            for grp in entry.get('host_groups', []):
                if not grp:
                    continue
                self.inventory.add_group(grp.get('name'))
                self.inventory.add_host(name, group=grp.get('name'))
