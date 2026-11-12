# Deployment

The compose file and what it needs: every container on an internal network, with the named exceptions (the connector's tunnel sidecar, the web page's sidecar, the push sender, the sources when real accounts are configured, the one-off model pull), the settings file with example values, and platform notes. Windows 11 with Docker Desktop is the tested platform.

**Status:** not built yet. Built in ([roadmap](../docs/roadmap.md)): stages B, D, F, G and I add to it; stage L (install and CI).
The design is in the [README](../README.md) and the [architecture](../docs/architecture.md).
