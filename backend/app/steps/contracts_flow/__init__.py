"""BE-19 · Verträge & Datenfluss (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24)."""

from app.pipeline.step import PipelineStep
from app.steps.contracts_flow.analyze import AnalyzeContractsStep
from app.steps.contracts_flow.dataflow import DataflowStep, DataflowViewStep
from app.steps.contracts_flow.matching import ModelContractsStep
from app.steps.contracts_flow.specs import ParseInfraStep, ParseOpenApiStep

STEPS: tuple[type[PipelineStep], ...] = (
    ParseOpenApiStep,
    ParseInfraStep,
    ModelContractsStep,
    AnalyzeContractsStep,
    DataflowStep,
    DataflowViewStep,
)
