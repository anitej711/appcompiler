"""AppCompiler backend package.

A compiler-style pipeline that lowers natural language into a validated,
executable application specification:

    NL -> Intent -> AppModel -> AppSpec -> Validate -> Repair -> Runtime

The LLM is confined to the front of the pipeline (S1 Intent, S2 Design).
Everything downstream (S3 schema lowering, S4 validation, S5 repair core,
S6 runtime) is deterministic, LLM-free Python.
"""

__version__ = "0.1.0"
