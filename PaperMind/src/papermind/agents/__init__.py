"""PaperMind Agent implementations."""

from .analysis_code_agent import AnalysisCodeAgent
from .bibliometric_agent import BibliometricAgent
from .data_quality_agent import DataQualityAgent
from .eda_agent import EDAAgent
from .figure_agent import FigureAgent
from .finalize_agent import AbstractAgent, KeywordsAgent, TitleAgent
from .gap_analysis_agent import GapAnalysisAgent
from .grounded_theory_agent import GroundedTheoryAgent
from .literature_collection_agent import LiteratureCollectionAgent
from .manuscript_agent import (
    DiscussionAgent,
    IntroductionAgent,
    ManuscriptAgent,
    MethodsAgent,
    ResultsAgent,
)
from .proposal_agent import ProposalAgent
from .protocol_agent import ProtocolAgent
from .rag_builder_agent import RAGBuilderAgent
from .stat_review_agent import StatReviewAgent

__all__ = [
    "AbstractAgent",
    "AnalysisCodeAgent",
    "BibliometricAgent",
    "DataQualityAgent",
    "DiscussionAgent",
    "EDAAgent",
    "FigureAgent",
    "GapAnalysisAgent",
    "GroundedTheoryAgent",
    "IntroductionAgent",
    "KeywordsAgent",
    "LiteratureCollectionAgent",
    "ManuscriptAgent",
    "MethodsAgent",
    "ProposalAgent",
    "ProtocolAgent",
    "RAGBuilderAgent",
    "ResultsAgent",
    "StatReviewAgent",
    "TitleAgent",
]
