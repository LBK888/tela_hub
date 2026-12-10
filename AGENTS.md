# Tela Hub development

- Python standard library only in the scheduler/server. Load GPU/VLM libraries
  only in the chosen external worker environment.
- UI and CLI call the same Service operations and task catalog.
- Preserve immutable dispatched configs and old worker bundles. A network timeout
  does not prove a worker stopped. Never silently regenerate missing artifacts.
- Keep one active group per machine and coordinate with the shared GPU lease.
- Program updates use versioned engine paths; never replace a running engine.
- Never commit models, hub_data, private assets, machine presets or credentials.
- Native Tela belongs to its own upstream repository, not this package.
- Validate with `python -m unittest discover -s tools -p 'test_*hub*.py'` and
  `python -m unittest discover -s tools -p test_native_jobs.py`.
- Build/install a wheel from another working directory before releasing changes.
