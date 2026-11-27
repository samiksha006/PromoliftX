"""Typed errors for the PromoLift X pipeline."""


class PipelineError(RuntimeError):
    """A pipeline stage failed or an input contract was violated."""


class MissingInputError(PipelineError):
    """A required input (file, run, table) is absent. The message says how to supply it."""
