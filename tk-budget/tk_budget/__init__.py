"""tk-budget: central shared time budget service."""

# One version for the add-on, the agent and the release tag (v<version>) since 0.22.6.
ADDON_VERSION = "0.22.10"  # = config.yaml
AGENT_VERSION = ADDON_VERSION  # = tk-agent/tk_agent/__init__.py; agents update to release v<ADDON_VERSION>
