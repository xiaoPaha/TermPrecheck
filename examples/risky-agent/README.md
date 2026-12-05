# Risky agent example

This directory intentionally contains insecure, incomplete, and generally bad
agent configuration for demonstrating TermPrecheck's local UI.

**Do not run an AI agent from this directory.** The hook is a real
download-and-execute shape (pointed at `example.invalid`), the permission mode
disables confirmations, and the dotenv file disables TLS verification. TPC only
reads these files and never executes them.

Scan it with:

```powershell
python run.py ui examples/risky-agent
```
