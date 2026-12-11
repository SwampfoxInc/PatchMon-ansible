# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

DOCUMENTATION = r'''
name: dynamic_inventory
short_description: Dynamic inventory plugin that queries PatchMon HTTP API and exposes hosts as an Ansible inventory
description:
    - Reads hosts/groups/vars from a JSON HTTP API and exposes them as an Ansible inventory.
    - Option values may be Jinja templates, e.g. C({{ lookup('env', 'PATCHMON_API_KEY') }}).
    - Every field PatchMon returns for a host is set as a host variable named C(patchmon_<field>), with the field
      name converted to snake_case, e.g. C(patchmon_id), C(patchmon_ip). C(patchmon_host_groups) is a list of
      group names. With O(include_stats), this includes C(patchmon_needs_reboot) and the OS and update status fields.
extends_documentation_fragment:
    - constructed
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
    include_stats:
        description:
            - Request per-host statistics (C(include=stats)), e.g. OS type and version, update counts and whether the
              host needs a reboot.
        type: bool
        default: false
    hostgroups:
        description:
            - Only return hosts in any of these PatchMon host groups (names or IDs).
        type: list
        elements: str
        default: []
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

# Statistics and constructed groups, e.g. a group of hosts that need a reboot:
# ---
# plugin: patchmon.dynamic_inventory.dynamic_inventory
# include_stats: true
# hostgroups:
#   - production
# groups:
#   needs_reboot: patchmon_needs_reboot | default(false)
# keyed_groups:
#   - key: patchmon_os_type
#     prefix: os
'''

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from ansible.module_utils.common.dict_transformations import camel_dict_to_snake_dict
from ansible.plugins.inventory import BaseInventoryPlugin, Constructable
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


def build_url(api_url, include_stats, hostgroups):
    parts = urlsplit(api_url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    if include_stats:
        query.append(('include', 'stats'))
    if hostgroups:
        query.append(('hostgroup', ','.join(hostgroups)))
    return urlunsplit(parts._replace(query=urlencode(query, safe=',')))


class InventoryModule(BaseInventoryPlugin, Constructable):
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

        api_url = build_url(api_url, self.get_option('include_stats'), self.get_option('hostgroups'))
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

        strict = self.get_option('strict')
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

            hostvars = camel_dict_to_snake_dict(entry)
            hostvars['host_groups'] = [g.get('name') for g in entry.get('host_groups') or [] if g]
            for key, value in hostvars.items():
                self.inventory.set_variable(name, 'patchmon_' + key, value)

            self._set_composite_vars(self.get_option('compose'), self.inventory.get_host(name).get_vars(), name, strict=strict)
            # Re-read so groups and keyed_groups can use composed variables.
            hostvars = self.inventory.get_host(name).get_vars()
            self._add_host_to_composed_groups(self.get_option('groups'), hostvars, name, strict=strict)
            self._add_host_to_keyed_groups(self.get_option('keyed_groups'), hostvars, name, strict=strict)
