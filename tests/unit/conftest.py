from __future__ import annotations

import os

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


@pytest.fixture(scope='session', autouse=True)
def collection_loader(tmp_path_factory):
    """Expose the repo as patchmon.dynamic_inventory so the plugin loads exactly as ansible-core loads it."""
    from ansible.plugins.loader import init_plugin_loader

    root = tmp_path_factory.mktemp('collections')
    ns = root / 'ansible_collections' / 'patchmon'
    ns.mkdir(parents=True)
    (ns / 'dynamic_inventory').symlink_to(REPO_ROOT)
    init_plugin_loader([str(root)])
