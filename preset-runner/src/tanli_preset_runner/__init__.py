"""tanli-preset-runner: external heavy-runtime plugin host for tanli-preset-analyst."""

__version__ = "0.1.0"


def get_plugin_registry():
    from .plugins import PLUGIN_REGISTRY
    return PLUGIN_REGISTRY
