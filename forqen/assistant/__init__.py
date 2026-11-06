"""ForQen AI assistant.

Workflow for every question:
    1. receive the question
    2. the AI model chooses read-only tools (or the deterministic router does, without AI)
    3. tools retrieve records and compute figures with each module's own calculations
    4. only those verified results (aggregated; names redacted by default) go to the model
    5. the model writes an explanation; a grounding check flags any figure not in the results
    6. the UI shows the answer with the period, source and calculation of every figure

`core/` is module-agnostic: modules plug in as `ModuleManifest`s listed in `plugins.build_registry()`.
The model never runs SQL or code and cannot change records.
"""
