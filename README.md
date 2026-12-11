# Ansible Collection - patchmon.dynamic_inventory

A dynamic inventory plugin for Ansible that queries the PatchMon HTTP JSON API and exposes hosts as an Ansible inventory.

## Description

The `dynamic_inventory` plugin allows you to use PatchMon as a dynamic inventory source for Ansible. It queries the PatchMon API to retrieve host information including hostnames, IP addresses, and group assignments, and automatically generates an Ansible inventory.

## Requirements

- **Ansible**: >= 2.19.0
- **Python**: 3.6+
- **Dependencies**: `requests >= 2.25.1`

## Installation

### Install from Ansible Galaxy

```bash
ansible-galaxy collection install patchmon.dynamic_inventory
```

### Install from Source

1. Clone the repository:
   ```bash
   git clone https://github.com/PatchMon/PatchMon-ansible.git
   cd PatchMon-ansible/patchmon/dynamic_inventory
   ```

2. Build the collection:
   ```bash
   ansible-galaxy collection build
   ```

3. Install the collection:
   ```bash
   ansible-galaxy collection install patchmon-dynamic_inventory-*.tar.gz
   ```

4. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Configuration

Create an inventory configuration file (e.g., `patchmon_inventory.yml`):

```yaml
---
plugin: patchmon.dynamic_inventory
api_url: http://localhost:3000/api/v1/api/hosts
api_key: your_api_key
api_secret: your_api_secret
verify_ssl: false
```

### Configuration Options

| Option | Environment variable | Description | Required | Default |
|--------|--------------------------|-------------|----------|---------|
| `plugin` | — | `patchmon.dynamic_inventory` or `patchmon.dynamic_inventory.dynamic_inventory` | ✅ | — |
| `api_url` | `PATCHMON_URL` | URL of the PatchMon API endpoint that returns JSON host data | ✅ | — |
| `api_key` | `PATCHMON_API_KEY` | API key for authentication | ✅ | — |
| `api_secret` | `PATCHMON_API_SECRET` | API secret for authentication | ✅ | — |
| `verify_ssl` | `PATCHMON_VERIFY_SSL` | Whether to verify SSL certificates when contacting the API | ❌ | `true` |
| `timeout` | — | Timeout in seconds for the API request | ❌ | `10` |
| `include_stats` | — | Request per-host statistics (`include=stats`): OS, update counts, `needs_reboot`, … | ❌ | `false` |
| `hostgroups` | — | Only return hosts in any of these PatchMon host groups (names or IDs) | ❌ | `[]` |
| `compose`, `groups`, `keyed_groups`, `strict` | — | Standard [constructed](https://docs.ansible.com/ansible/latest/collections/ansible/builtin/constructed_inventory.html) options, applied to the `patchmon_*` variables | ❌ | — |

Values in the file take precedence over environment variables. String values may be Jinja
templates (see [Example 3](#example-3-using-environment-variables)). Do not end `api_url` with a
`/`.

The plugin only claims `.yml`/`.yaml` files whose top-level `plugin:` line names it, so other
YAML inventory sources in the same directory are left to their own plugins.

## Usage

### Basic Usage

Run Ansible commands with the inventory file:

```bash
# List all hosts
ansible-inventory -i patchmon_inventory.yml --list

# Ping all hosts
ansible all -i patchmon_inventory.yml -m ping

# Run a playbook
ansible-playbook -i patchmon_inventory.yml playbook.yml
```

### Configure as Default Inventory

Add to your `ansible.cfg`:

```ini
[defaults]
inventory = patchmon_inventory.yml
[inventory]
enable_plugins = patchmon.dynamic_inventory.dynamic_inventory
```

### Using in Playbooks

Create a playbook (e.g., `ping.yml`):

```yaml
---
- name: Test connectivity to all hosts
  hosts: all
  gather_facts: no
  tasks:
    - name: Ping hosts
      ansible.builtin.ping:
```

Run the playbook:

```bash
ansible-playbook ping.yml
```

## API Response Format

The plugin expects the PatchMon API to return JSON in the following format:

```json
{
  "hosts": [
    {
      "hostname": "server1.example.com",
      "ip": "192.168.1.10",
      "host_groups": [
        {
          "name": "web_servers"
        },
        {
          "name": "production"
        }
      ]
    },
    {
      "hostname": "server2.example.com",
      "ip": "192.168.1.11",
      "host_groups": [
        {
          "name": "db_servers"
        },
        {
          "name": "production"
        }
      ]
    }
  ]
}
```

### Inventory Mapping

- **Hostname**: The `hostname` field is used as the Ansible host name
- **IP Address**: The `ip` field is mapped to the `ansible_host` variable
- **Groups**: Each entry in `host_groups` creates an Ansible group, and hosts are assigned to these groups
- **Host variables**: Every field of the host is also set as `patchmon_<field>`, with the field name
  converted to snake_case (e.g. `patchmon_id`, `patchmon_ip`, `patchmon_hostname`).
  `patchmon_host_groups` is a list of group names. With `include_stats: true` the statistics fields
  are included too, e.g. `patchmon_needs_reboot` and `patchmon_os_type`.

## Examples

### Example 1: List Inventory

```bash
ansible-inventory -i patchmon_inventory.yml --list
```

Output:
```json
{
    "_meta": {
        "hostvars": {
            "server1.example.com": {
                "ansible_host": "192.168.1.10"
            },
            "server2.example.com": {
                "ansible_host": "192.168.1.11"
            }
        }
    },
    "all": {
        "children": [
            "ungrouped",
            "web_servers",
            "db_servers",
            "production"
        ]
    },
    "db_servers": {
        "hosts": [
            "server2.example.com"
        ]
    },
    "production": {
        "hosts": [
            "server1.example.com",
            "server2.example.com"
        ]
    },
    "web_servers": {
        "hosts": [
            "server1.example.com"
        ]
    }
}
```

### Example 2: Target Specific Groups

```bash
# Run on web servers only
ansible-playbook -i patchmon_inventory.yml playbook.yml --limit web_servers

# Run on production hosts only
ansible-playbook -i patchmon_inventory.yml playbook.yml --limit production
```

### Example 3: Using Environment Variables

To keep credentials out of the file, set `PATCHMON_URL`, `PATCHMON_API_KEY` and
`PATCHMON_API_SECRET` in the environment and leave the options out:

```yaml
---
plugin: patchmon.dynamic_inventory.dynamic_inventory
```

Jinja templates also work, e.g. for differently named variables:

```yaml
---
plugin: patchmon.dynamic_inventory
api_url: http://localhost:3000/api/v1/api/hosts
api_key: "{{ lookup('env', 'MY_PATCHMON_KEY') }}"
api_secret: "{{ lookup('env', 'MY_PATCHMON_SECRET') }}"
verify_ssl: false
```

### Example 4: Groups from Statistics

`include_stats` adds per-host statistics; the constructed options turn them into groups:

```yaml
---
plugin: patchmon.dynamic_inventory.dynamic_inventory
include_stats: true
hostgroups:
  - production
groups:
  needs_reboot: patchmon_needs_reboot | default(false)
keyed_groups:
  - key: patchmon_os_type
    prefix: os
```

```bash
ansible-inventory -i patchmon_inventory.yml --graph needs_reboot
```

## Authentication

The plugin uses HTTP Basic Authentication with the provided `api_key` and `api_secret`. Make sure these credentials have the necessary permissions to query the PatchMon API.

## SSL Verification

By default, SSL certificate verification is enabled (`verify_ssl: true`). For development or self-signed certificates, you can disable it by setting `verify_ssl: false`. **Note:** Disabling SSL verification is not recommended for production environments.

## Troubleshooting

### Test API Connectivity

```bash
# Test the API endpoint directly
curl -u "api_key:api_secret" http://localhost:3000/api/v1/api/hosts/
```

### Debug Inventory

```bash
# Show detailed inventory information
ansible-inventory -i patchmon_inventory.yml --list --debug

# Test with verbose output
ansible-inventory -i patchmon_inventory.yml --list -v
```

### Common Issues

1. **Authentication Errors**: Verify that your `api_key` and `api_secret` are correct
2. **Connection Errors**: Check that the `api_url` is accessible and the API is running
3. **JSON Parsing Errors**: Ensure the API returns valid JSON in the expected format
4. **Missing Hosts**: Verify that the API response contains a `hosts` array

## Development

### Testing

Unit tests mock the API, so they need no PatchMon server:

```bash
pip install ansible-core pytest requests
pytest tests/unit
```

Test the plugin against a real PatchMon:

```bash
# Test inventory parsing
ansible-inventory -i patchmon_inventory.yml --list

# Test with a playbook
ansible-playbook -i patchmon_inventory.yml ping.yml
```

### Contributing

Contributions are welcome! Please follow these steps:

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## License

AGPL-3.0-or-later

See the [LICENSE](LICENSE) file for details.

## Authors

- Steve Libonati <stevelibonati@yahoo.com>

## Links

- **Repository**: https://github.com/PatchMon/PatchMon-ansible
- **Issues**: https://github.com/PatchMon/PatchMon-ansible/issues
